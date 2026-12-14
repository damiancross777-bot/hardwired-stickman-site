"""Assemble the rough cut with FFmpeg: each clip is fitted to its paragraph's narration length.

- clip longer than the narration  -> trimmed
- clip shorter than the narration  -> slowed (up to --max-slow), then the last frame is held
- clip missing but a still exists  -> slow Ken Burns zoom on the still
Optional looped music under the voice, and a sentence-level captions.srt for CapCut.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import storyboard as sbmod
from common import duration, log, need_ffmpeg, run

W, H, FPS = 1920, 1080, 30
VF = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}"
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-an"]


def plan_clip(clip_len: float, target: float, max_slow: float) -> tuple[float, float]:
    """-> (slow factor, seconds of last-frame hold). Pure function, easy to test."""
    if clip_len >= target:
        return 1.0, 0.0
    slow = min(target / clip_len, max_slow)
    return slow, max(0.0, target - clip_len * slow)


def make_segment(clip: Path | None, still: Path | None, target: float, out: Path, max_slow: float) -> str:
    if clip is not None:
        slow, hold = plan_clip(duration(clip), target, max_slow)
        vf = VF + (f",setpts={slow:.5f}*PTS" if slow > 1.0001 else "")
        if hold > 0.01:
            vf += f",tpad=stop_mode=clone:stop_duration={hold:.3f}"
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip), "-vf", vf, "-t", f"{target:.3f}", *ENC, str(out)])
        return "clip" + (f" slowed x{slow:.2f}" if slow > 1.0001 else "") + (f" +hold {hold:.1f}s" if hold > 0.01 else "")
    frames = max(1, int(target * FPS))
    zoom = (f"scale={W * 2}:{H * 2},zoompan=z='min(zoom+0.0004,1.15)':d={frames}:s={W}x{H}:fps={FPS}")
    run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(still), "-vf", zoom,
         "-t", f"{target:.3f}", *ENC, str(out)])
    return "still (Ken Burns)"


def fmt_srt(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(sentences: list[dict], path: Path) -> None:
    lines = []
    for i, s in enumerate(sentences, 1):
        lines += [str(i), f"{fmt_srt(s['start'])} --> {fmt_srt(s['end'])}", s["text"], ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def cmd_assemble(a, sb: sbmod.Storyboard) -> None:
    need_ffmpeg()
    root = Path(a.out)
    voice, timings = root / "voiceover.mp3", root / "timings.json"
    if not (voice.exists() and timings.exists()):
        sys.exit("Run `voiceover` first (assembly times each clip to the narration).")
    tm = json.loads(timings.read_text())
    clip_dir = root / ("clips" if (root / "clips").exists() else "clips_flow")
    if not clip_dir.exists():
        sys.exit("No clips folder found (run `videos`, or put Flow downloads in clips_flow/ as clip_001.mp4 ...).")
    seg_dir = root / "segments"; seg_dir.mkdir(exist_ok=True)
    segs, report = [], []
    for row in sorted(tm["scenes"], key=lambda r: r["n"]):
        n = row["n"]
        target = max(1.0, row["end"] - row["start"])
        clip = clip_dir / f"clip_{n:03d}.mp4"
        still = root / "images" / f"scene_{n:03d}.png"
        clip = clip if clip.exists() else None
        still = still if still.exists() else None
        if clip is None and still is None:
            report.append(f"scene {n}: NO clip and NO image - skipped (gap of {target:.1f}s)"); continue
        seg = seg_dir / f"seg_{n:03d}.mp4"
        report.append(f"scene {n}: {target:.1f}s <- " + make_segment(clip, still, target, seg, a.max_slow))
        segs.append(seg)
    if not segs:
        sys.exit("Nothing to assemble.")
    lst = seg_dir / "list.txt"
    lst.write_text("".join(f"file '{s.resolve()}'\n" for s in segs))
    video = root / "video_silent.mp4"
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)])

    final = root / "final.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-i", str(voice)]
    if a.music:
        cmd += ["-stream_loop", "-1", "-i", a.music, "-filter_complex",
                f"[2:a]volume={a.music_volume}[m];[1:a][m]amix=inputs=2:duration=first:dropout_transition=0[a]",
                "-map", "0:v", "-map", "[a]"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{duration(video):.3f}", str(final)]
    run(cmd)
    write_srt(tm["sentences"], root / "captions.srt")
    (root / "assembly_report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    log("\n".join(report))
    log(f"\nrough cut: {final}  ({duration(final):.1f}s)   captions: {root / 'captions.srt'}")
    short = len(tm["scenes"]) - len(segs)
    if short:
        log(f"WARNING: {short} scene(s) had no footage; see assembly_report.txt")
