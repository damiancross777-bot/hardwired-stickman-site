from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTENT_DIR = ROOT / "content"
EPISODES_DIR = CONTENT_DIR / "episodes"
SITE_DIR = ROOT / "site"
PUBLIC_DIR = ROOT / "public"
OUTPUT_DIR = ROOT / "output"

# Per-episode card artwork (added 28 Jul 2026). Every episode card on the
# homepage/list pages used to render the same static card-stickman.svg, which
# made the grid visually monotonous. Source of truth is the production side:
# episodes/<episode_dir>/web/<image> -- sync_web_images.py copies whatever it
# finds there to EPISODE_IMAGES_DIR/<slug>.<ext>, keeping offplatform/ a
# self-contained repo that never reads the production tree at build time (only
# import_episode.py and sync_web_images.py cross that boundary, by design).
EPISODE_IMAGES_DIR = CONTENT_DIR / "episode_images"

# Order matters -- first match wins when an episode has more than one file.
CARD_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")

# Placeholder written by import_episode.py before a video is live. Must never
# be treated as a usable image URL.
_THUMB_PLACEHOLDER = "VIDEO_ID"


def find_card_image(slug: str) -> Path | None:
    """The synced card image for this slug, or None. Extension-agnostic."""
    for ext in CARD_IMAGE_EXTS:
        candidate = EPISODE_IMAGES_DIR / f"{slug}{ext}"
        if candidate.is_file():
            return candidate
    return None


# Magic-byte signatures -> the extension the file SHOULD have. Deliberately no
# Pillow dependency: offplatform/ keeps its own minimal venv, separate from the
# video pipeline's, and sniffing four headers doesn't justify adding one.
_IMAGE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
)


def sniff_image_ext(path: Path) -> str | None:
    """True extension of an image file from its CONTENT, or None if it isn't
    an image at all.

    Added 28 Jul 2026 after two real problems in the same batch of thumbnails:
    one file was saved as "maxresdefault.ong" (a typo -- silently skipped,
    leaving that episode on the fallback tile with no warning), and another was
    genuine WebP data saved with a .png extension (would be served as
    Content-Type: image/png by a static host, since Cloudflare Pages maps by
    extension). Picking files by content instead of by filename fixes both:
    a typo'd extension still works, and the destination is always named for
    what the bytes actually are.
    """
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
    except OSError:
        return None
    for signature, ext in _IMAGE_SIGNATURES:
        if head.startswith(signature):
            return ext
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    return None


def find_web_image(episode_dir: Path) -> tuple[Path, str] | None:
    """(path, true_extension) of the first usable image in a production
    episode's web/ folder, or None. Sorted so the choice is deterministic when
    several files are present. Selection is by file CONTENT, not filename, so a
    mistyped extension doesn't silently drop the episode's artwork."""
    web = episode_dir / "web"
    if not web.is_dir():
        return None
    for path in sorted(web.iterdir()):
        if not path.is_file() or path.name.lower() == "readme.txt":
            continue
        ext = sniff_image_ext(path)
        if ext:
            return path, ext
    return None


def usable_thumbnail_url(episode: dict[str, Any]) -> str | None:
    """episode['thumbnail_url'] if it points at a real video, else None."""
    url = (episode.get("thumbnail_url") or "").strip()
    if not url or _THUMB_PLACEHOLDER in url:
        return None
    return url


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_site() -> dict[str, Any]:
    return load_json(CONTENT_DIR / "site.json")


def load_episodes(include_drafts: bool = False) -> list[dict[str, Any]]:
    episodes: list[dict[str, Any]] = []
    for path in sorted(EPISODES_DIR.glob("*.json")):
        episode = load_json(path)
        episode["_source_path"] = str(path)
        if include_drafts or episode.get("status") == "published":
            episodes.append(episode)
    episodes.sort(key=lambda item: item.get("published_at", ""), reverse=True)
    return episodes


def parse_datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def format_date(value: str) -> str:
    dt = parse_datetime(value)
    # "%-d" (no leading zero) isn't supported by Windows' strftime -- build it manually instead.
    return dt.strftime(f"{dt.day} %B %Y")


def slugify_simple(value: str) -> str:
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def ensure_clean_dir(path: Path) -> None:
    if path.exists():
        import shutil
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)


def absolute_url(site_url: str, path: str) -> str:
    return site_url.rstrip("/") + "/" + path.lstrip("/")
