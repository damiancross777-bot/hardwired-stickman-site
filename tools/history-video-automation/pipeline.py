#!/usr/bin/env python3
"""Automate the manual Google Flow workflow: stills -> first/last-frame clips.

  parse   pasted ChatGPT output  -> storyboard.json
  images  every scene image (+ thumbnail) with Gemini image models
  videos  every clip, start frame = image N, end frame = image N+1 (Veo 3.1)
  run     parse + images + videos
  export-flow  write a folder for the "Flow Automation" Chrome extension
          (Shivanshu85/Google-Flow-Automation) instead of using the Veo API

Set GEMINI_API_KEY (https://aistudio.google.com/apikey). Re-running skips
anything already on disk, so it is safe to resume after a failure.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import sys
import time
from pathlib import Path

import storyboard as sbmod

IMAGE_MODEL = os.getenv("IMAGE_MODEL", "gemini-2.5-flash-image")
VIDEO_MODEL = os.getenv("VIDEO_MODEL", "veo-3.1-generate-preview")
# Approximate USD per second of video, for the pre-flight estimate only.
# Check current pricing at https://ai.google.dev/gemini-api/docs/pricing
PRICE_PER_SEC = {"veo-3.1-generate-preview": 0.40, "veo-3.1-fast-generate-preview": 0.15}


def log(msg: str) -> None:
    print(msg, flush=True)


def client():
    from google import genai
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        sys.exit("Set GEMINI_API_KEY first (https://aistudio.google.com/apikey).")
    return genai.Client(api_key=key)


def retry(fn, what: str, tries: int = 5):
    delay = 5
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - SDK raises several types
            msg = str(e)
            transient = any(t in msg for t in ("429", "500", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "timed out"))
            if attempt == tries or not transient:
                raise
            log(f"  {what}: {msg[:90]} - retry {attempt}/{tries - 1} in {delay}s")
            time.sleep(delay)
            delay *= 2


def pmap(fn, items, workers: int):
    """Run fn over items concurrently; collect failures instead of aborting."""
    failures = []
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fn, i): i for i in items}
        for f in cf.as_completed(futs):
            try:
                f.result()
            except Exception as e:  # noqa: BLE001
                failures.append((futs[f], e))
                log(f"  FAILED {futs[f]}: {str(e)[:200]}")
    return failures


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
    if not a.yes and sys.stdin.isatty():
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


# ---------------------------------------------------------------- cli
def load_sb(a) -> sbmod.Storyboard:
    root = Path(a.out); root.mkdir(parents=True, exist_ok=True)
    paths = [Path(p) for p in (a.inputs or [])]
    store = root / "storyboard.json"
    if not paths and store.exists():
        paths = [store]
    if not paths:
        sys.exit("No input. Pass the pasted ChatGPT text file(s), e.g. prompts.txt")
    sb = sbmod.load(paths)
    store.write_text(__import__("json").dumps(sb.to_json(), indent=2, ensure_ascii=False))
    n_i = sum(1 for s in sb.scenes.values() if s.image_prompt)
    n_v = sum(1 for s in sb.scenes.values() if s.video_prompt)
    log(f"storyboard: {len(sb.scenes)} scenes, {n_i} image prompts, {n_v} video prompts, "
        f"thumbnail {'yes' if sb.thumbnail_prompt else 'no'}")
    return sb


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["parse", "images", "videos", "run", "export-flow"])
    p.add_argument("inputs", nargs="*", help="text/JSON files with the pasted ChatGPT prompts")
    p.add_argument("-o", "--out", default="project", help="project folder (default: ./project)")
    p.add_argument("--only", type=int, nargs="*", help="only these scene numbers")
    p.add_argument("--force", action="store_true", help="regenerate even if the file exists")
    p.add_argument("--dry-run", action="store_true", help="show what would run; spend nothing")
    p.add_argument("--yes", action="store_true", help="skip the spend confirmation")
    p.add_argument("--image-model", default=IMAGE_MODEL)
    p.add_argument("--video-model", default=VIDEO_MODEL,
                   help="veo-3.1-generate-preview (best) or veo-3.1-fast-generate-preview (cheaper)")
    p.add_argument("--resolution", default="720p", choices=["720p", "1080p"])
    p.add_argument("--keep-audio", action="store_true", help="keep Veo's generated audio (default: off)")
    p.add_argument("--workers", type=int, default=4, help="parallel image requests")
    p.add_argument("--video-workers", type=int, default=3, help="parallel video jobs")
    a = p.parse_args()

    sb = load_sb(a)
    failures = []
    if a.command in ("images", "run"):
        failures += cmd_images(a, sb)
    if a.command in ("videos", "run"):
        failures += cmd_videos(a, sb)
    if a.command == "export-flow":
        cmd_export_flow(a, sb)
    if failures:
        log(f"\n{len(failures)} failed; re-run the same command to retry just those.")
        sys.exit(1)
    log("done")


if __name__ == "__main__":
    main()
