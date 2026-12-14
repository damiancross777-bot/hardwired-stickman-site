#!/usr/bin/env python3
"""Build tools/dist/animated-history-video.zip (skill folder at the zip root, as skill uploaders expect)."""
import zipfile
from pathlib import Path

src = Path(__file__).resolve().parent / "animated-history-video"
out = Path(__file__).resolve().parent / "dist" / "animated-history-video.zip"
out.parent.mkdir(exist_ok=True)
SKIP = {"__pycache__", ".pytest_cache", ".git", ".env", "project"}
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(src.rglob("*")):
        if p.is_file() and not (set(p.relative_to(src).parts) & SKIP) and p.suffix != ".pyc":
            info = zipfile.ZipInfo(f"{src.name}/{p.relative_to(src).as_posix()}")
            info.external_attr = (0o755 if p.suffix == ".sh" else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
print(out, out.stat().st_size, "bytes")
