#!/usr/bin/env python3
"""Animated history video pipeline: topic -> script -> stills -> clips -> voiceover -> rough cut.

Content steps (need GEMINI_API_KEY; voiceover needs ELEVENLABS_API_KEY; assemble needs ffmpeg):
  ideas      10 topic ideas                                   -> ideas.json
  plan       topic -> script, look cards, image + animation prompts, thumbnail, SEO -> storyboard.json
  parse      pasted ChatGPT output (manual route)            -> storyboard.json
  images     every scene still (+ thumbnail), Gemini image models
  videos     every clip, start frame = image N, end frame = image N+1 (Veo 3.1)
  voices     list your ElevenLabs voices
  voiceover  narration for the whole script + per-scene timings
  assemble   rough cut: clips fitted to the narration, captions.srt
  auto       plan -> images -> videos -> voiceover -> assemble in one go
  run        parse + images + videos

Use your Flow account instead of the Veo API for the clips:
  export-flow / export-swissmarley / export-ffroliva / export-flow-mcp

Keys can be exported or put in a .env file in the folder you run from. Re-running skips anything
already on disk, so it is safe to resume after a failure.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shlex
import sys
import time
from pathlib import Path

import storyboard as sbmod
from common import client, load_dotenv, log, pmap, retry  # noqa: F401
import assemble as asm
import plan as planner
import voice

IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gemini-2.5-flash-image")
VIDEO_MODEL = os.getenv("VIDEO_MODEL", "veo-3.1-generate-preview")
# Approximate USD per second of video, for the pre-flight estimate only.
# Check current pricing at https://ai.google.dev/gemini-api/docs/pricing
PRICE_PER_SEC = {"veo-3.1-generate-preview": 0.40, "veo-3.1-fast-generate-preview": 0.15}


# ---------------------------------------------------------------- images
def gen_image(c, prompt: str, out: Path, model: str, aspect: str) -> None:
    from google.genai import types
    def call():
        r = c.models.generate_content(
            model=model,
            contents=[prompt],
            config=types.GenerateContentConfig(
                response_modalities=["IMAGE"],
                image_config=types.ImageConfig(aspect_ratio=aspect),
            ),
        )
        for cand in r.candidates or []:
            for part in cand.content.parts or []:
                if part.inline_data and part.inline_data.data:
                    return part.inline_data.data
        raise RuntimeError(f"no image returned (blocked or text-only reply): {getattr(r, 'text', '')[:150]}")
    out.write_bytes(retry(call, out.name))
    log(f"  saved {out.name}")


def cmd_images(a, sb) -> list:
    out = Path(a.out) / "images"; out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for s in sb.ordered():
        if a.only and s.n not in a.only:
            continue
        dest = out / f"scene_{s.n:03d}.png"
        if s.image_prompt and (a.force or not dest.exists()):
            jobs.append((s.image_prompt, dest))
    thumb = out / "thumbnail.png"
    if sb.thumbnail_prompt and not a.only and (a.force or not thumb.exists()):
        jobs.append((sb.thumbnail_prompt, thumb))
    log(f"images: {len(jobs)} to generate with {a.image_model}")
    if a.dry_run or not jobs:
        return []
    c = client()
    return pmap(lambda j: gen_image(c, j[0], j[1], a.image_model, "16:9"), jobs, a.workers)


# ---------------------------------------------------------------- videos
def gen_clip(c, prompt: str, start: Path, end: Path | None, out: Path, model: str,
             seconds: int, resolution: str, audio: bool) -> None:
    from google.genai import types
    def img(p: Path):
        return types.Image(image_bytes=p.read_bytes(), mime_type="image/png")
    cfg = dict(aspect_ratio="16:9", resolution=resolution, number_of_videos=1)
    if end is not None:
        cfg["last_frame"] = img(end)   # Veo interpolation: start -> end
        seconds = 8                    # Veo requires 8s when a last frame is used
    cfg["duration_seconds"] = seconds
    # generate_audio is only accepted on some backends; add it only when asked
    # to disable it, and fall back silently if the API rejects the field.
    def submit(with_audio_flag: bool):
        conf = dict(cfg)
        if with_audio_flag:
            conf["generate_audio"] = False
        return c.models.generate_videos(
            model=model, prompt=prompt, image=img(start),
            config=types.GenerateVideosConfig(**conf))
    def call():
        try:
            op = submit(not audio)
        except Exception as e:  # noqa: BLE001
            if "generate_audio" in str(e) or "generateAudio" in str(e):
                op = submit(False)
            else:
                raise
        t0 = time.time()
        while not op.done:
            if time.time() - t0 > 20 * 60:
                raise TimeoutError("Veo operation exceeded 20 minutes")
            time.sleep(10)
            op = c.operations.get(op)
        if op.error:
            raise RuntimeError(f"Veo error: {op.error}")
        vids = op.response.generated_videos if op.response else None
        if not vids:
            raise RuntimeError("Veo returned no video (likely filtered by safety); "
                               "try rewording that scene's prompt")
        c.files.download(file=vids[0].video)
        vids[0].video.save(str(out))
    retry(call, out.name, tries=3)
    log(f"  saved {out.name}")


def cmd_videos(a, sb) -> list:
    root = Path(a.out)
    imgs = root / "images"; out = root / "clips"; out.mkdir(parents=True, exist_ok=True)
    scenes = sb.ordered()
    nums = [s.n for s in scenes]
    jobs, missing = [], []
    for i, s in enumerate(scenes):
        if a.only and s.n not in a.only:
            continue
        dest = out / f"clip_{s.n:03d}.mp4"
        if dest.exists() and not a.force:
            continue
        start = imgs / f"scene_{s.n:03d}.png"
        nxt = scenes[i + 1].n if i + 1 < len(scenes) else None
        end = imgs / f"scene_{nxt:03d}.png" if nxt else None
        pending = a.dry_run and a.command == "run"   # images will exist by then
        if not start.exists() and not pending:
            missing.append(start.name); continue
        if end is not None and not end.exists() and not pending:
            missing.append(end.name); end = None  # fall back to start-frame only
        if not s.video_prompt:
            missing.append(f"video prompt for scene {s.n}"); continue
        jobs.append((s, start, end, dest))
    if missing:
        log("skipping (missing): " + ", ".join(missing))
    secs = sum(8 if j[2] else min(max(j[0].duration or 8, 4), 8) for j in jobs)
    price = PRICE_PER_SEC.get(a.video_model)
    est = f" ~ ${secs * price:,.2f} at ${price}/s (approximate)" if price else ""
    log(f"videos: {len(jobs)} clips, {secs}s total with {a.video_model}{est}")
    if a.dry_run or not jobs:
        return []
    if not a.yes:
        if not sys.stdin.isatty():
            sys.exit("Spending needs approval: re-run with --yes once the cost above is accepted.")
        if input("Proceed and spend that? [y/N] ").strip().lower() != "y":
            sys.exit("aborted")
    c = client()
    def run(j):
        s, start, end, dest = j
        gen_clip(c, s.video_prompt, start, end, dest, a.video_model,
                 s.duration or 8, a.resolution, a.keep_audio)
    return pmap(run, jobs, a.video_workers)


# ---------------------------------------------------------------- flow export
FLOW_README = """Flow Automation export  (extension: https://github.com/Shivanshu85/Google-Flow-Automation)

Uses your own Google Flow account/credits instead of the Gemini API.

1. chrome://extensions -> Developer mode -> Load unpacked -> the extension folder.
2. Open a Flow project (labs.google/fx/tools/flow). The side panel appears.
3. Mode: "Frame to Video". Image option: "First and last frame images for each prompt"
   (2 images per prompt). Model: Veo 3.1. Aspect: 16:9.
4. Upload EVERY file in frames/ at once, then click the "Name" sort button.
   The extension gives prompt i the images at positions 2i and 2i+1, so the order
   must be 001a, 001b, 002a, 002b ... Check the thumbnails before running.
5. Upload prompts.txt (or paste it). Prompts are blank-line separated.
6. Add to Queue -> Run. Clip i = start frame (a) -> end frame (b).
   The LAST clip has a single frame (no next scene), as in the manual workflow.
"""


def cmd_export_flow(a, sb) -> list:
    root = Path(a.out)
    imgs, out = root / "images", root / "flow_export"
    frames = out / "frames"; frames.mkdir(parents=True, exist_ok=True)
    scenes = [s for s in sb.ordered() if s.video_prompt]
    if not scenes:
        sys.exit("No video prompts found; paste the video clip prompts into the input file.")
    import shutil
    paras, problems = [], []
    for i, s in enumerate(scenes, 1):
        pair = [("a", s.n)]
        if i < len(scenes):
            pair.append(("b", scenes[i].n))
        for tag, n in pair:
            src = imgs / f"scene_{n:03d}.png"
            if not src.exists():
                problems.append(src.name); continue
            shutil.copyfile(src, frames / f"{i:03d}{tag}_scene_{n:03d}.png")
        paras.append(s.video_prompt)
    if problems:
        sys.exit("Missing images (run `images` first): " + ", ".join(sorted(set(problems))))
    (out / "prompts.txt").write_text("\n\n".join(paras) + "\n", encoding="utf-8")
    (out / "README.txt").write_text(FLOW_README, encoding="utf-8")
    log(f"flow export: {len(paras)} prompts, {len(list(frames.iterdir()))} frames -> {out}")
    return []


# ---------------------------------------------------------------- other Flow back-ends
def flow_clips(a, sb) -> list[dict]:
    """Clip N: start = image N, end = image N+1 (last clip: start only). Absolute paths."""
    imgs = (Path(a.out) / "images").resolve()
    scenes = [s for s in sb.ordered() if s.video_prompt]
    if not scenes:
        sys.exit("No video prompts found; paste the video clip prompts into the input file.")
    clips, missing = [], []
    for i, s in enumerate(scenes):
        start = imgs / f"scene_{s.n:03d}.png"
        end = imgs / f"scene_{scenes[i + 1].n:03d}.png" if i + 1 < len(scenes) else None
        for f in (start, end):
            if f is not None and not f.exists():
                missing.append(f.name)
        clips.append({"n": s.n, "prompt": s.video_prompt, "start": start, "end": end})
    if missing:
        sys.exit("Missing images (run `images` first): " + ", ".join(sorted(set(missing))))
    return clips


def _q(s: str) -> str:  # JSON string == valid double-quoted YAML scalar
    return json.dumps(s, ensure_ascii=False)


def cmd_export_swissmarley(a, sb) -> list:
    out = Path(a.out) / "flow_export_swissmarley"; out.mkdir(parents=True, exist_ok=True)
    lines = ["jobs:"]
    for c in flow_clips(a, sb):
        lines += [f"  - id: clip-{c['n']:03d}", "    type: video",
                  f"    project: {_q(a.flow_project)}", f"    prompt: {_q(c['prompt'])}"]
        if a.flow_model:
            lines.append(f"    model: {_q(a.flow_model)}")
        lines += ['    ratio: "16:9"', f"    duration: {a.flow_duration}", "    outputs: 1",
                  f"    startFrame: {_q(str(c['start']))}"]
        if c["end"]:
            lines.append(f"    endFrame: {_q(str(c['end']))}")
    (out / "pipeline.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "README.txt").write_text(
        "Tool: https://github.com/swissmarley/gflow-cli  (npm i -g @swissmarley/gflow-cli)\n"
        "1. gflow auth login      (sign in once in the Chrome window it opens)\n"
        "2. gflow doctor\n"
        "3. Create/open the Flow project named in pipeline.yaml (or edit `project:`).\n"
        "4. gflow batch pipeline.yaml --continue-on-failure --out ./clips_flow\n"
        "Jobs run one at a time. Try the first job alone before the whole batch.\n", encoding="utf-8")
    log(f"swissmarley export -> {out / 'pipeline.yaml'}")
    return []


def cmd_export_ffroliva(a, sb) -> list:
    out = Path(a.out) / "flow_export_ffroliva"; out.mkdir(parents=True, exist_ok=True)
    clips_dir = (Path(a.out) / "clips_flow").resolve()
    sh = ["#!/usr/bin/env bash", "# Generated. Tool: https://github.com/ffroliva/gflow-cli  (pip install gflow-cli)",
          "# Each call is billed in Flow credits and is NOT retried automatically; run one first.",
          "set -u", f'mkdir -p {shlex.quote(str(clips_dir))}', ""]
    for c in flow_clips(a, sb):
        cmd = ["gflow", "video", "i2v", "--initial-frame", str(c["start"])]
        if c["end"]:
            cmd += ["--end-frame", str(c["end"])]
        cmd += ["--aspect", "16:9", "--duration", str(a.flow_duration)]
        if a.flow_model:
            cmd += ["--model", a.flow_model]
        if a.flow_project_id:
            cmd += ["--project", a.flow_project_id]
        if a.max_credits is not None:
            cmd += ["--max-credits", str(a.max_credits)]
        cmd += ["--out-file", str(clips_dir / f"clip_{c['n']:03d}.mp4"), c["prompt"]]
        sh.append(f"[ -f {shlex.quote(str(clips_dir / ('clip_%03d.mp4' % c['n'])))} ] || "
                  + " ".join(shlex.quote(x) for x in cmd))
    p = out / "run_gflow.sh"
    p.write_text("\n".join(sh) + "\n", encoding="utf-8"); p.chmod(0o755)
    log(f"ffroliva export -> {p}  (skips clips that already exist)")
    return []


def cmd_export_flow_mcp(a, sb) -> list:
    out = Path(a.out) / "flow_export_flow_mcp"; out.mkdir(parents=True, exist_ok=True)
    scenes = []
    for c in flow_clips(a, sb):
        sc = {"prompt": c["prompt"], "type": "video", "aspect_ratio": "16:9",
              "first_frame": str(c["start"]), "max_credits": a.max_credits or 25}
        if c["end"]:
            sc["last_frame"] = str(c["end"])
        if a.flow_model:
            sc["model"] = a.flow_model
        if a.flow_duration and a.flow_model and "omni" in a.flow_model.lower():
            sc["duration"] = a.flow_duration
        scenes.append(sc)
    payload = {"project": a.flow_project, "scenes": scenes}
    (out / "flow_generate.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "ask_claude.txt").write_text(
        "With the flow-mcp tools connected, call flow_status first. Then call flow_generate\n"
        f"with exactly the JSON in {out / 'flow_generate.json'} (do not edit prompts or frames).\n"
        "Keep calling flow_wait until finished is true, and tell me which scenes failed.\n"
        "Do this for the first scene alone before queueing the rest.\n", encoding="utf-8")
    log(f"flow-mcp export: {len(scenes)} scenes -> {out}")
    return []


# ---------------------------------------------------------------- cli
def load_sb(a) -> sbmod.Storyboard:
    root = Path(a.out); root.mkdir(parents=True, exist_ok=True)
    paths = [Path(p) for p in (a.inputs or [])]
    store = root / "storyboard.json"
    if not paths and store.exists():
        paths = [store]
    if not paths:
        sys.exit(f"No storyboard in {root}. Run `plan --topic \"...\"` first, or pass pasted prompt files (e.g. prompts.txt).")
    sb = sbmod.load(paths)
    store.write_text(json.dumps(sb.to_json(), indent=2, ensure_ascii=False))
    n_i = sum(1 for s in sb.scenes.values() if s.image_prompt)
    n_v = sum(1 for s in sb.scenes.values() if s.video_prompt)
    log(f"storyboard: {len(sb.scenes)} scenes, {n_i} image prompts, {n_v} video prompts, "
        f"thumbnail {'yes' if sb.thumbnail_prompt else 'no'}")
    return sb


def add_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("command", choices=["ideas", "plan", "parse", "images", "videos", "voices", "voiceover",
                                       "assemble", "auto", "run", "export-flow", "export-swissmarley",
                                       "export-ffroliva", "export-flow-mcp"])
    p.add_argument("inputs", nargs="*", help="(parse/run/export) text or JSON files with pasted ChatGPT prompts")
    p.add_argument("-o", "--out", default="project", help="project folder (default: ./project)")
    p.add_argument("--topic", help="video topic (plan/auto)")
    p.add_argument("--minutes", type=int, default=5, help="target video length (default 5)")
    p.add_argument("--niche", default="", help="optional focus for `ideas`")
    p.add_argument("--pick", type=int, help="use idea N from ideas.json as the topic")
    p.add_argument("--master-prompt", help="your own style/master prompt file (.md/.txt/.pdf); default: references/house-style.md")
    p.add_argument("--only", type=int, nargs="*", help="only these scene numbers")
    p.add_argument("--force", action="store_true", help="regenerate even if the file exists")
    p.add_argument("--dry-run", action="store_true", help="show what would run; spend nothing")
    p.add_argument("--yes", action="store_true", help="skip the spend confirmation")
    p.add_argument("--stop-after", choices=["plan", "images", "videos", "voiceover"], help="auto: stop after this stage")
    p.add_argument("--image-model", default=IMAGE_MODEL)
    p.add_argument("--video-model", default=VIDEO_MODEL,
                   help="veo-3.1-generate-preview (best) or veo-3.1-fast-generate-preview (cheaper)")
    p.add_argument("--resolution", default="720p", choices=["720p", "1080p"])
    p.add_argument("--keep-audio", action="store_true", help="keep Veo's generated audio (default: off)")
    p.add_argument("--voice", default=os.getenv("ELEVEN_VOICE_ID"), help="ElevenLabs voice id (or ELEVEN_VOICE_ID)")
    p.add_argument("--eleven-model", default=voice.DEFAULT_MODEL)
    p.add_argument("--voice-chunk-chars", type=int, default=4500, help="max characters per ElevenLabs request")
    p.add_argument("--voice-speed", type=float, default=1.0)
    p.add_argument("--max-slow", type=float, default=1.25, help="assemble: slow a short clip by at most this factor")
    p.add_argument("--music", help="assemble: background music file (looped under the voice)")
    p.add_argument("--music-volume", type=float, default=0.12)
    p.add_argument("--flow-project", default="history_video", help="Flow project name (export-* commands)")
    p.add_argument("--flow-project-id", default=None, help="existing Flow project id (export-ffroliva)")
    p.add_argument("--flow-model", default=None, help="model label as that tool names it; omit for Flow's default")
    p.add_argument("--flow-duration", type=int, default=8, help="clip seconds for export-* (default 8)")
    p.add_argument("--max-credits", type=int, default=None, help="per-clip credit cap, where the tool supports it")
    p.add_argument("--workers", type=int, default=4, help="parallel image requests")
    p.add_argument("--video-workers", type=int, default=3, help="parallel video jobs")


def resolve_topic(a) -> str:
    if a.topic:
        return a.topic
    ideas = Path(a.out) / "ideas.json"
    if a.pick and ideas.exists():
        items = json.loads(ideas.read_text())
        if 1 <= a.pick <= len(items):
            return items[a.pick - 1]["title"]
    sys.exit("Give a topic: --topic \"...\" (or run `ideas`, then --pick N).")


def cmd_ideas(a) -> None:
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    items = planner.make_ideas(client(), planner.load_master(a.master_prompt), a.minutes, a.niche)
    (out / "ideas.json").write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    for i, it in enumerate(items, 1):
        log(f"{i:>2}. {it.get('title')}\n     {it.get('era', '')} | {it.get('hook', '')} | {it.get('virality', '')}")
    log(f"\nPick one: pipeline.py plan --pick N -o {a.out} --minutes {a.minutes}")


def confirm(msg: str, a) -> None:
    log(msg)
    if not a.yes and not a.dry_run:
        if not sys.stdin.isatty():
            sys.exit("Not confirmed (non-interactive). Re-run with --yes to approve the spend.")
        if input("Proceed? [y/N] ").strip().lower() != "y":
            sys.exit("aborted")


def cmd_auto(a) -> list:
    store = Path(a.out) / "storyboard.json"
    if not store.exists() or a.force:
        planner.run_plan(client(), Path(a.out), resolve_topic(a), a.minutes, a.master_prompt)
    if a.stop_after == "plan":
        return []
    sb = load_sb(a)
    failures = cmd_images(a, sb)
    if failures or a.stop_after == "images":
        return failures
    confirm(f"About to generate {len(sb.scenes)} clips with {a.video_model} and a voiceover "
            "(both billed). Review images/ first if you haven't.", a)
    a.yes = True  # one confirmation covers the clip step
    failures = cmd_videos(a, sb)
    if failures or a.stop_after == "videos":
        return failures
    voice.cmd_voiceover(a, sb)
    if a.stop_after == "voiceover":
        return []
    asm.cmd_assemble(a, sb)
    return []


def main() -> None:
    load_dotenv()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_args(p)
    a = p.parse_args()
    failures = []
    if a.command == "ideas":
        return cmd_ideas(a)
    if a.command == "voices":
        for vid, name, desc in voice.list_voices():
            log(f"{vid}  {name}  {desc}")
        return
    if a.command == "plan":
        planner.run_plan(client(), Path(a.out), resolve_topic(a), a.minutes, a.master_prompt)
        return
    if a.command == "auto":
        failures = cmd_auto(a)
    else:
        sb = load_sb(a)
        if a.command in ("images", "run"):
            failures += cmd_images(a, sb)
        if a.command in ("videos", "run"):
            failures += cmd_videos(a, sb)
        if a.command == "voiceover":
            voice.cmd_voiceover(a, sb)
        if a.command == "assemble":
            asm.cmd_assemble(a, sb)
        exporters = {"export-flow": cmd_export_flow, "export-swissmarley": cmd_export_swissmarley,
                     "export-ffroliva": cmd_export_ffroliva, "export-flow-mcp": cmd_export_flow_mcp}
        if a.command in exporters:
            exporters[a.command](a, sb)
    if failures:
        log(f"\n{len(failures)} failed; re-run the same command to retry just those.")
        sys.exit(1)
    log("done")


if __name__ == "__main__":
    main()
