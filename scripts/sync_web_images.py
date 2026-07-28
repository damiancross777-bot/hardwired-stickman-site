"""Copy per-episode card artwork from production into the site repo.

Source:      <production>/episodes/<episode_dir>/web/<first image>
Destination: offplatform/content/episode_images/<slug>.<ext>

Why this exists as its own script rather than folding into import_episode.py:
import_episode.py REWRITES an episode's whole JSON draft, and most of these
episodes have been hand-edited since they were imported -- re-running it just
to pick up an image would either need --force (clobbering that hand-editing)
or wouldn't run at all. This script only ever copies image files; it cannot
touch an episode's JSON, so it's safe to run on the whole library at any time.
import_episode.py calls the same helper for genuinely new episodes, so a fresh
import doesn't need a separate sync step.

Which file gets picked, when an episode's web/ folder holds several: the first
by sorted filename among .jpg/.jpeg/.png/.webp. Name the one you want "01-..."
if that matters. The destination filename is always the SLUG, not the source
name, so build_site.py can find it without an index.

Usage (from offplatform/):
    .venv\\Scripts\\python.exe scripts\\sync_web_images.py            # all episodes
    .venv\\Scripts\\python.exe scripts\\sync_web_images.py <slug> ...  # just these
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

from common import (
    EPISODE_IMAGES_DIR, find_web_image, load_episodes, usable_thumbnail_url
)

OFFPLATFORM_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_EPISODES = OFFPLATFORM_ROOT.parent / "episodes"


def sync_one(episode: dict) -> str:
    """Copy this episode's web/ image in if there is one. Returns a short
    status string for the caller to print -- never raises on a missing folder
    or missing image, since neither is an error (the build falls back)."""
    slug = episode["slug"]
    episode_dir_name = (episode.get("_source") or {}).get("episode_dir")
    if not episode_dir_name:
        return f"{slug}: no _source.episode_dir recorded -- skipped"

    episode_dir = PRODUCTION_EPISODES / episode_dir_name
    if not episode_dir.is_dir():
        return f"{slug}: production folder {episode_dir_name} not found -- skipped"

    found = find_web_image(episode_dir)
    if found is None:
        fallback = ("will fall back to the YouTube thumbnail"
                    if usable_thumbnail_url(episode)
                    else "will fall back to the stock SVG")
        # Distinguish "folder is empty" from "folder has files but none of them
        # are images" -- the second is nearly always a mistake worth surfacing
        # (a .txt, a PSD, a zero-byte file) rather than reporting as a plain
        # absence.
        web = episode_dir / "web"
        strays = [p.name for p in sorted(web.iterdir())
                  if p.is_file() and p.name.lower() != "readme.txt"] if web.is_dir() else []
        if strays:
            return (f"{slug}: {len(strays)} file(s) in {episode_dir_name}/web/ "
                    f"but none are images ({', '.join(strays[:3])}) -- {fallback}")
        return f"{slug}: no image in {episode_dir_name}/web/ -- {fallback}"

    source, true_ext = found
    EPISODE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    # Clear any previously-synced image for this slug first, so swapping a
    # .png for a .jpg doesn't leave both on disk with find_card_image()
    # silently preferring the stale one by extension order.
    for existing in EPISODE_IMAGES_DIR.glob(f"{slug}.*"):
        if existing.suffix.lower() != true_ext:
            existing.unlink()

    destination = EPISODE_IMAGES_DIR / f"{slug}{true_ext}"
    shutil.copy2(source, destination)
    kb = destination.stat().st_size / 1024
    note = ""
    if source.suffix.lower() not in (true_ext, ".jpeg" if true_ext == ".jpg" else true_ext):
        note = f"  [source named {source.suffix} but is really {true_ext}]"
    return (f"{slug}: {episode_dir_name}/web/{source.name} -> "
            f"{destination.name} ({kb:.0f} KB){note}")


def main() -> None:
    wanted = {a.strip() for a in sys.argv[1:] if a.strip()}
    episodes = load_episodes(include_drafts=True)
    if wanted:
        episodes = [e for e in episodes if e["slug"] in wanted]
        missing = wanted - {e["slug"] for e in episodes}
        for slug in sorted(missing):
            print(f"  !! no episode JSON with slug {slug!r}")

    if not episodes:
        print("Nothing to sync.")
        return

    copied = 0
    for episode in episodes:
        line = sync_one(episode)
        print(f"  {line}")
        if " -> " in line:
            copied += 1
    print(f"\nSynced {copied}/{len(episodes)} episode card image(s) "
          f"into {EPISODE_IMAGES_DIR}")


if __name__ == "__main__":
    main()
