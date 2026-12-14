"""Voiceover with ElevenLabs, plus per-paragraph timings so clips can be synced to the narration.

Uses the with-timestamps endpoint: audio comes back with per-character timing, which gives each
script paragraph (scene) an exact start/end. Long scripts are split on paragraph boundaries and the
neighbouring text is sent as context (previous_text / next_text) so delivery stays consistent.
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

import storyboard as sbmod
from common import duration, log, need_ffmpeg, retry, run

API = "https://api.elevenlabs.io/v1"
DEFAULT_MODEL = os.getenv("ELEVEN_MODEL", "eleven_multilingual_v2")


def _key() -> str:
    k = os.getenv("ELEVENLABS_API_KEY") or os.getenv("ELEVEN_API_KEY")
    if not k:
        sys.exit("Set ELEVENLABS_API_KEY first (https://elevenlabs.io/app/settings/api-keys).")
    return k


def _request(url: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode() if body is not None else None,
        headers={"xi-api-key": _key(), "Content-Type": "application/json", "User-Agent": "animated-history-video"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def list_voices() -> list[tuple[str, str, str]]:
    data = _request(f"{API}/voices")
    return [(v["voice_id"], v.get("name", ""), (v.get("labels") or {}).get("description", ""))
            for v in data.get("voices", [])]


def chunk_paragraphs(paras: list[str], max_chars: int) -> list[list[int]]:
    """Group paragraph indexes so each chunk's text stays under max_chars."""
    chunks, cur, size = [], [], 0
    for i, p in enumerate(paras):
        add = len(p) + 2
        if cur and size + add > max_chars:
            chunks.append(cur); cur, size = [], 0
        cur.append(i); size += add
    if cur:
        chunks.append(cur)
    return chunks


def sentence_spans(text: str) -> list[tuple[int, int]]:
    spans, pos = [], 0
    for m in re.finditer(r"[^.!?…]+[.!?…]+[\"')\]]*\s*|[^.!?…]+$", text):
        if m.group().strip():
            spans.append((m.start(), m.end()))
        pos = m.end()
    return spans or [(0, len(text))]


def synthesize(paras: list[str], voice_id: str, model: str, max_chars: int, workdir: Path,
               stability: float = 0.5, similarity: float = 0.75, speed: float = 1.0) -> dict:
    """Returns timings dict and writes workdir/chunk_XX.mp3. Chunk audio offsets are summed."""
    workdir.mkdir(parents=True, exist_ok=True)
    scenes, sentences, files = [], [], []
    offset = 0.0
    chunks = chunk_paragraphs(paras, max_chars)
    for ci, idxs in enumerate(chunks):
        texts = [paras[i] for i in idxs]
        text = "\n\n".join(texts)
        starts, p = [], 0
        for t in texts:
            starts.append(p); p += len(t) + 2
        prev = paras[idxs[0] - 1][-500:] if idxs[0] > 0 else None
        nxt = paras[idxs[-1] + 1][:500] if idxs[-1] + 1 < len(paras) else None
        body = {"text": text, "model_id": model,
                "voice_settings": {"stability": stability, "similarity_boost": similarity, "speed": speed}}
        if prev: body["previous_text"] = prev
        if nxt: body["next_text"] = nxt
        log(f"  voice chunk {ci + 1}/{len(chunks)} ({len(text)} chars)")
        res = retry(lambda: _request(f"{API}/text-to-speech/{voice_id}/with-timestamps?output_format=mp3_44100_128",
                                     body), "elevenlabs")
        mp3 = workdir / f"chunk_{ci:02d}.mp3"
        mp3.write_bytes(base64.b64decode(res["audio_base64"]))
        files.append(mp3)
        al = res.get("alignment") or res.get("normalized_alignment")
        if not al or len(al["character_start_times_seconds"]) < len(text) * 0.9:
            raise RuntimeError("ElevenLabs returned no usable timing data for this chunk")
        st, en = al["character_start_times_seconds"], al["character_end_times_seconds"]
        last = lambda ch: min(ch, len(st) - 1)  # noqa: E731 - tolerate tiny length drift
        for local, pi in enumerate(idxs):
            a, b = starts[local], starts[local] + len(texts[local]) - 1
            scenes.append({"index": pi, "start": offset + st[last(a)], "speech_end": offset + en[last(b)]})
            for s0, s1 in sentence_spans(texts[local]):
                seg = texts[local][s0:s1].strip()
                sentences.append({"index": pi, "text": seg, "start": offset + st[last(a + s0)],
                                  "end": offset + en[last(a + max(s0, s1 - 1))]})
        offset += duration(mp3)
    return {"scenes": scenes, "sentences": sentences, "files": [str(f) for f in files], "total": offset}


def cmd_voiceover(a, sb: sbmod.Storyboard) -> None:
    need_ffmpeg()
    scenes = sb.ordered()
    paras = [s.script_line for s in scenes]
    if not all(paras):
        sys.exit("Every scene needs its script line (run `plan`, or include 'Script Line:' in your prompts file).")
    if not a.voice:
        sys.exit("Pass --voice VOICE_ID (list yours with: pipeline.py voices).")
    out = Path(a.out); work = out / "voice"
    mp3 = out / "voiceover.mp3"
    if mp3.exists() and (out / "timings.json").exists() and not a.force:
        log("voiceover: exists, skipping (use --force to redo)"); return
    chars = sum(len(p) for p in paras)
    log(f"voiceover: {len(paras)} paragraphs, {chars} chars, voice {a.voice}, model {a.eleven_model}")
    if a.dry_run:
        return
    t = synthesize(paras, a.voice, a.eleven_model, a.voice_chunk_chars, work, speed=a.voice_speed)
    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{Path(f).resolve()}'\n" for f in t["files"]))
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-c:a", "libmp3lame", "-b:a", "192k", str(mp3)])
    total = duration(mp3)
    # scene i spans from its first word to the next scene's first word (keeps natural pauses)
    rows = sorted(t["scenes"], key=lambda r: r["index"])
    for k, r in enumerate(rows):
        r["n"] = scenes[r["index"]].n
        r["end"] = rows[k + 1]["start"] if k + 1 < len(rows) else total
    json.dump({"total": total, "scenes": rows, "sentences": t["sentences"]},
              open(out / "timings.json", "w"), indent=2)
    log(f"voiceover: {total:.1f}s -> {mp3}")
