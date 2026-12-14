"""Topic -> complete storyboard with the Gemini API (the master-prompt steps, automated).

  ideas : 10 topic ideas                              -> ideas.json
  plan  : research + script, look cards, image and animation prompts per paragraph,
          thumbnail prompt and SEO package            -> storyboard.json, script.txt,
                                                         look_cards.json, seo.md
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import storyboard as sbmod
from common import SKILL_ROOT, TEXT_MODEL, log, retry

STYLE_TAG = (
    "Cinematic painterly art-house 3D animation frame, European animated feature film quality, "
    "semi-stylized character proportions with oversized prominent rosy-tipped noses and large "
    "dark-dot eyes with white catchlights, matte hand-painted brush-stroke textures on all surfaces, "
    "rich warm natural color palette, strong directional atmospheric lighting with volumetric haze, "
    "depth layers with atmospheric perspective, 16:9 horizontal. NOT Pixar, NOT Disney, NOT DreamWorks, "
    "NOT clean CGI, NOT cute, NOT chibi, NOT storybook illustration, NOT flat 2D, NOT anime."
)
VIDEO_SUFFIX = ("Maintain painterly matte textured art-house animation quality throughout. Smooth natural "
                "movement. NO morphing, NO style shift to clean CGI, NO Pixar/Disney look.")
WORDS_PER_MIN = 165
BATCH = 6


def load_master(path: str | None) -> str:
    p = Path(path) if path else SKILL_ROOT / "references" / "house-style.md"
    if not p.exists():
        raise SystemExit(f"Master prompt not found: {p}")
    if p.suffix.lower() == ".pdf":
        try:
            return subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True,
                                  text=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            raise SystemExit("Could not read the PDF (needs `pdftotext`). Save it as .txt/.md and retry.")
    return p.read_text(encoding="utf-8")


def _gen(c, system: str, prompt: str, *, schema=None, search=False, model: str = TEXT_MODEL):
    from google.genai import types
    cfg = {"system_instruction": system, "temperature": 0.9 if not schema else 0.6}
    if schema:
        cfg["response_mime_type"] = "application/json"
        cfg["response_schema"] = schema
    if search:
        cfg["tools"] = [types.Tool(google_search=types.GoogleSearch())]
    r = retry(lambda: c.models.generate_content(
        model=model, contents=prompt, config=types.GenerateContentConfig(**cfg)), "gemini")
    text = (r.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned no text (blocked or empty response)")
    if schema:
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        return json.loads(text)
    return text


# ------------------------------------------------------------------ ideas
IDEA_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"}, "who": {"type": "STRING"}, "era": {"type": "STRING"},
    "key_events": {"type": "STRING"}, "hook": {"type": "STRING"},
    "thumbnail_idea": {"type": "STRING"}, "virality": {"type": "STRING"}},
    "required": ["title", "hook"]}}


def make_ideas(c, master: str, minutes: int, niche: str = "") -> list[dict]:
    prompt = (f"Generate 10 viral video ideas for a {minutes}-minute animated history video. "
              f"{('Focus area: ' + niche + '. ') if niche else ''}"
              "At least 5 are 'The ENTIRE History of [place/empire] in X Minutes' overviews; at least 2 are "
              "'How [number/group] [brutally/secretly] [action]' or 'The [adjective] [trap/betrayal] That "
              "[changed/destroyed] [X] Forever'; at least 1 is 'How [everyday item] Shaped [history]'; at least 1 "
              "is 'A Day in the Life of [person] in [era]'. Avoid oversaturated topics. For each: title, who, era, "
              "3 key events with years, a one-sentence hook, thumbnail idea, virality score 1-10 with reason.")
    return _gen(c, master, prompt, schema=IDEA_SCHEMA)


# ------------------------------------------------------------------ script
def parse_script(text: str) -> list[str]:
    paras = []
    for m in re.finditer(r"§\s*(\d+)\s*[:.)-]?\s*(.+?)(?=\n\s*§\s*\d+|\Z)", text, re.S):
        body = re.sub(r"\s+", " ", m[2]).strip()
        if body:
            paras.append(body)
    return paras


def make_script(c, master: str, topic: str, minutes: int) -> list[str]:
    target = minutes * WORDS_PER_MIN
    lo, hi = int(target * 0.95), int(target * 1.05)
    base = (f"Topic: {topic}\nVideo length: {minutes} minutes. Research the topic thoroughly with web search, then "
            f"write the complete voiceover script of {lo}-{hi} words.\nOutput ONLY numbered paragraphs, each on its own "
            "line starting with § and the number (§1, §2, ...). Each paragraph is 15-40 words. No headings, "
            "no stage directions, nothing but the narration.")
    text = _gen(c, master, base, search=True)
    paras = parse_script(text)
    words = sum(len(p.split()) for p in paras)
    if not paras or not (target * 0.88 <= words <= target * 1.12):
        log(f"  script is {words} words (target {lo}-{hi}); asking for one revision")
        fix = (f"{base}\n\nYour previous draft had {words} words across {len(paras)} paragraphs. Rewrite the whole "
               f"script to land between {lo} and {hi} words.\n\nPrevious draft:\n{text}")
        text = _gen(c, master, fix, search=True)
        paras = parse_script(text) or paras
        words = sum(len(p.split()) for p in paras)
    if not paras:
        raise RuntimeError("Could not parse any § paragraphs from the model's script")
    log(f"  script: {len(paras)} paragraphs, {words} words (~{words / WORDS_PER_MIN:.1f} min)")
    return paras


# ------------------------------------------------------------------ cards, prompts, extras
CARD_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "name": {"type": "STRING"}, "card": {"type": "STRING"}}, "required": ["name", "card"]}}
SCENE_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "n": {"type": "INTEGER"}, "shot": {"type": "STRING"},
    "image_prompt": {"type": "STRING"}, "video_prompt": {"type": "STRING"}},
    "required": ["n", "shot", "image_prompt", "video_prompt"]}}
EXTRA_SCHEMA = {"type": "OBJECT", "properties": {
    "thumbnail_prompt": {"type": "STRING"}, "title": {"type": "STRING"}, "description": {"type": "STRING"},
    "tags": {"type": "ARRAY", "items": {"type": "STRING"}}},
    "required": ["thumbnail_prompt", "title", "description", "tags"]}


def make_cards(c, master: str, paras: list[str]) -> list[dict]:
    script = "\n".join(f"§{i} {p}" for i, p in enumerate(paras, 1))
    return _gen(c, master, "Create the character look cards (individuals and recurring groups) for this script, "
                "following the look-card rules exactly. Each card is one dense paragraph, ready to paste verbatim "
                f"into image prompts.\n\nSCRIPT:\n{script}", schema=CARD_SCHEMA)


def make_scenes(c, master: str, paras: list[str], cards: list[dict]) -> dict[int, dict]:
    cards_txt = "\n".join(f"- {k['name']}: {k['card']}" for k in cards)
    out: dict[int, dict] = {}
    prev_shots: list[str] = []
    for start in range(0, len(paras), BATCH):
        idx = list(range(start + 1, min(start + BATCH, len(paras)) + 1))
        block = "\n".join(f"§{i} {paras[i - 1]}" for i in idx)
        prompt = (f"CHARACTER LOOK CARDS (paste the full text of a card, word for word, into every image prompt "
                  f"where that character or group appears):\n{cards_txt}\n\n"
                  f"Previous shot types used: {', '.join(prev_shots[-2:]) or 'none'} (do not repeat the last one).\n\n"
                  f"Write, for EACH of these paragraphs, an image prompt and an animation (video) prompt, "
                  f"following the image and animation prompt rules. Return one item per paragraph with n set to the "
                  f"paragraph number.\n\n{block}")
        got = {}
        for attempt in range(2):
            items = _gen(c, master, prompt, schema=SCENE_SCHEMA)
            got = {int(i["n"]): i for i in items if int(i["n"]) in idx}
            if set(got) == set(idx):
                break
            log(f"  batch {idx[0]}-{idx[-1]}: got {sorted(got)}; retrying")
        missing = set(idx) - set(got)
        if missing:
            raise RuntimeError(f"Model did not return prompts for paragraphs {sorted(missing)}")
        for n in idx:
            out[n] = got[n]
            prev_shots.append(got[n].get("shot", ""))
        log(f"  prompts for paragraphs {idx[0]}-{idx[-1]} done")
    return out


def make_extras(c, master: str, topic: str, minutes: int, paras: list[str]) -> dict:
    return _gen(c, master, f"Topic: {topic}. Video length {minutes} minutes. Using the thumbnail formula, write ONE "
                "thumbnail image prompt. Then write the YouTube title (under 60 characters), the description (hook "
                "first line, 2-3 sentence summary, timestamps, subscribe line, disclaimer, hashtags) and 15-20 tags.\n\n"
                "SCRIPT:\n" + "\n".join(paras), schema=EXTRA_SCHEMA)


def ensure_suffix(text: str, suffix: str) -> str:
    text = text.strip()
    return text if suffix[:60] in text else f"{text} {suffix}"


def run_plan(c, out: Path, topic: str, minutes: int, master_path: str | None = None) -> sbmod.Storyboard:
    out.mkdir(parents=True, exist_ok=True)
    master = load_master(master_path)
    log(f"1/4 script for: {topic} ({minutes} min)")
    paras = make_script(c, master, topic, minutes)
    (out / "script.txt").write_text("\n\n".join(f"§{i} {p}" for i, p in enumerate(paras, 1)), encoding="utf-8")
    log("2/4 character look cards")
    cards = make_cards(c, master, paras)
    (out / "look_cards.json").write_text(json.dumps(cards, indent=2, ensure_ascii=False), encoding="utf-8")
    log("3/4 image and animation prompts")
    scenes = make_scenes(c, master, paras, cards)
    log("4/4 thumbnail and SEO package")
    extra = make_extras(c, master, topic, minutes, paras)

    sb = sbmod.Storyboard()
    for n, text in enumerate(paras, 1):
        s = sb.scene(n)
        s.script_line = text
        s.image_prompt = ensure_suffix(scenes[n]["image_prompt"], STYLE_TAG)
        s.video_prompt = ensure_suffix(scenes[n]["video_prompt"], VIDEO_SUFFIX)
    sb.thumbnail_prompt = extra["thumbnail_prompt"].strip()
    (out / "storyboard.json").write_text(json.dumps(sb.to_json(), indent=2, ensure_ascii=False), encoding="utf-8")
    tags = ", ".join(extra.get("tags", []))
    (out / "seo.md").write_text(f"# {extra['title']}\n\n{extra['description']}\n\n## Tags\n{tags}\n", encoding="utf-8")
    log(f"plan saved: {len(paras)} scenes -> {out / 'storyboard.json'}  (review it before generating)")
    return sb
