"""Parse the master prompt's ChatGPT output into a structured storyboard.

You paste ChatGPT's batches (image prompts, video prompts, thumbnail prompt)
into one or more text files. This module pulls the prompts out, so nothing
has to be copied one at a time.

Recognised blocks (case-insensitive, markdown bold/headers/quotes tolerated):

    IMAGE 3 — for Script §3
    Script Line: "..."
    Image Prompt: "..."

    VIDEO CLIP 3 — from Image 3
    Narration during this clip: "..."
    Seedance Animation Prompt: "..."
    Duration: 8 seconds

    THUMBNAIL PROMPT: "..."        (or a block headed "THUMBNAIL")
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# Markdown emphasis markers only (**bold**, __bold__). Single * _ # ` characters are
# kept because they can be legitimate prompt content.
_MD = re.compile(r"\*\*|__")
_LEAD = re.compile(r"^[\s#>]+")
_IMG_HDR = re.compile(r"^\W*IMAGE\s*#?\s*(\d+)\b", re.I)
_VID_HDR = re.compile(r"^\W*VIDEO\s*CLIP\s*#?\s*(\d+)\b", re.I)
_THUMB_HDR = re.compile(r"^\W*THUMBNAIL\b", re.I)
_IMG_PROMPT = re.compile(r"^\W*(?:image\s+)?prompt\s*:\s*(.*)$", re.I)
_VID_PROMPT = re.compile(r"^\W*(?:\w+\s+)?animation\s+prompt\s*:\s*(.*)$", re.I)
_THUMB_PROMPT = re.compile(r"^\W*(?:thumbnail\s+)?(?:image\s+)?prompt\s*:\s*(.*)$", re.I)
_NARRATION = re.compile(r"^\W*narration[^:]*:\s*(.*)$", re.I)
_SCRIPT_LINE = re.compile(r"^\W*script\s+line\s*:\s*(.*)$", re.I)
_DURATION = re.compile(r"^\W*duration\s*:\s*(\d+)", re.I)
_STOP = re.compile(r"^\W*(?:aspect\s+ratio|model|duration|script\s+line|narration|"
                   r"should\s+i|type\s+(?:yes|next|skip)|batch\s+\d|✅|📸|🎬)", re.I)


def _clean(text: str) -> str:
    text = _MD.sub("", text).strip()
    # strip one layer of wrapping quotes (straight or curly)
    if len(text) >= 2 and text[0] in "\"“'" and text[-1] in "\"”'":
        text = text[1:-1].strip()
    return re.sub(r"\s+", " ", text)


@dataclass
class Scene:
    n: int
    image_prompt: str = ""
    video_prompt: str = ""
    script_line: str = ""
    duration: int | None = None


@dataclass
class Storyboard:
    scenes: dict[int, Scene] = field(default_factory=dict)
    thumbnail_prompt: str = ""

    def scene(self, n: int) -> Scene:
        return self.scenes.setdefault(n, Scene(n))

    def ordered(self) -> list[Scene]:
        return [self.scenes[k] for k in sorted(self.scenes)]

    def to_json(self) -> dict:
        return {
            "thumbnail_prompt": self.thumbnail_prompt,
            "scenes": [vars(s) for s in self.ordered()],
        }

    @classmethod
    def from_json(cls, data: dict) -> "Storyboard":
        sb = cls(thumbnail_prompt=data.get("thumbnail_prompt", ""))
        for s in data["scenes"]:
            sb.scenes[s["n"]] = Scene(**s)
        return sb


def parse_text(text: str, sb: Storyboard | None = None) -> Storyboard:
    sb = sb or Storyboard()
    kind: str | None = None  # "img" | "vid" | "thumb"
    scene: Scene | None = None
    capture: tuple[str, list[str]] | None = None  # (field, lines)

    def flush():
        nonlocal capture
        if not capture:
            return
        name, lines = capture
        value = _clean(" ".join(lines))
        if value:
            if name == "thumb":
                sb.thumbnail_prompt = value
            else:
                setattr(scene, name, value)
        capture = None

    for raw in text.splitlines():
        line = _LEAD.sub("", _MD.sub("", raw)).strip()
        if m := _IMG_HDR.match(line):
            flush(); kind = "img"; scene = sb.scene(int(m[1])); continue
        if m := _VID_HDR.match(line):
            flush(); kind = "vid"; scene = sb.scene(int(m[1])); continue
        if _THUMB_HDR.match(line):
            flush(); kind = "thumb"; scene = None
            if m := _THUMB_PROMPT.match(line):
                capture = ("thumb", [m[1]])
            continue
        if kind is None:
            continue
        if kind == "thumb":
            if capture is None and (m := _THUMB_PROMPT.match(line)):
                capture = ("thumb", [m[1]])
            elif capture is not None:
                if _STOP.match(line):
                    flush()
                else:
                    capture[1].append(line)
            continue

        if m := _SCRIPT_LINE.match(line):
            flush(); capture = ("script_line", [m[1]]); continue
        if kind == "img" and (m := _IMG_PROMPT.match(line)):
            flush(); capture = ("image_prompt", [m[1]]); continue
        if kind == "vid" and (m := _VID_PROMPT.match(line)):
            flush(); capture = ("video_prompt", [m[1]]); continue
        if m := _DURATION.match(line):
            flush(); scene.duration = int(m[1]); continue
        if _NARRATION.match(line):
            flush(); continue  # narration is the script paragraph; not needed here
        if capture is not None:
            if _STOP.match(line):
                flush()
            elif line and not set(line) <= set("-—_=– "):
                capture[1].append(line)
    flush()
    return sb


def load(paths: list[Path]) -> Storyboard:
    sb = Storyboard()
    for p in paths:
        if p.suffix == ".json":
            data = json.loads(p.read_text())
            other = Storyboard.from_json(data)
            for n, s in other.scenes.items():
                cur = sb.scene(n)
                for k, v in vars(s).items():
                    if v:
                        setattr(cur, k, v)
            sb.thumbnail_prompt = other.thumbnail_prompt or sb.thumbnail_prompt
        else:
            parse_text(p.read_text(encoding="utf-8"), sb)
    return sb
