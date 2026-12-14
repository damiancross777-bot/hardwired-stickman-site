"""Shared helpers: logging, .env loading, API clients, retry, parallel map."""
from __future__ import annotations

import concurrent.futures as cf
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
TEXT_MODEL = os.getenv("TEXT_MODEL", "gemini-2.5-pro")


def log(msg: str) -> None:
    print(msg, flush=True)


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables win."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip("'\""))


def client():
    from google import genai
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        sys.exit("Set GEMINI_API_KEY first (https://aistudio.google.com/apikey).")
    return genai.Client(api_key=key)


def need_ffmpeg() -> None:
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found. Install FFmpeg (mac: brew install ffmpeg, "
                     "windows: winget install Gyan.FFmpeg, linux: apt install ffmpeg).")


def run(cmd: list[str]) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {r.stderr.strip()[-600:]}")
    return r.stdout


def duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(path)])
    return float(out.strip())


def retry(fn, what: str, tries: int = 5):
    delay = 5
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - SDKs raise several types
            msg = str(e)
            transient = any(t in msg for t in ("429", "500", "502", "503", "RESOURCE_EXHAUSTED",
                                               "UNAVAILABLE", "timed out"))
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
