---
name: animated-history-video
description: Make a faceless animated history documentary video end to end from a topic - research and script, consistent character look cards, painterly image prompts, first/last-frame stills, Veo clips, ElevenLabs voiceover, and a narration-synced rough cut with captions - using one local pipeline. Use when the user wants to create, continue or resume an AI history/documentary YouTube video, automate the Google Flow / Veo image-to-video workflow, generate scene stills and first-last-frame clips from a script, or turn a script into a voiced rough cut.
---

# Animated history video pipeline

Drives a local Python pipeline (this skill's `scripts/` folder) that automates: topic ideas, script,
look cards, per-paragraph image and animation prompts, stills, first/last-frame clips, voiceover with
timings, and an FFmpeg rough cut. Run every command from a dedicated project folder (not the skill
folder). Call the script as `python <skill-dir>/scripts/pipeline.py <command> -o project ...`, where
`<skill-dir>` is the folder containing this SKILL.md.

## Before starting (check, don't assume)
1. `python --version` is 3.10+; `pip install -r <skill-dir>/requirements.txt` has been run.
2. `ffmpeg -version` works (needed for voiceover and assemble).
3. Keys exist as environment variables or in `.env` in the working folder: `GEMINI_API_KEY` (plan, images,
   Veo clips) and `ELEVENLABS_API_KEY` (voiceover). Never print, log, commit or paste a key; if one is
   missing, tell the user where to get it (aistudio.google.com/apikey, elevenlabs.io) and stop.
4. Ask the user for: topic (or run `ideas` and let them choose), length in minutes (5, 10 or 15 are
   the sweet spots), and for voiceover an ElevenLabs voice id (`pipeline.py voices` lists theirs).

## Workflow with approval gates
Money is spent at steps 3-5. Never use `--yes` for a step the user has not approved.

1. **Plan (cheap).** `pipeline.py ideas -o project --minutes N` then `pipeline.py plan -o project --pick K
   --minutes N` (or `plan --topic "..."`). Show the user `project/script.txt`, `project/look_cards.json`
   and a couple of image prompts from `project/storyboard.json`. Offer edits (they can edit the JSON/text
   directly); do not continue until they approve the script.
2. **Stills (cheap, ~one image per paragraph).** `pipeline.py images -o project`. Show a few
   `project/images/scene_*.png` and `thumbnail.png`. Regenerate any weak scene with
   `images --only 7 --force` after improving its prompt in storyboard.json. Consecutive images become
   the start and end frame of each clip, so a bad still affects two clips.
3. **Clip cost check.** `pipeline.py videos -o project --dry-run` prints the clip count, seconds and an
   approximate price. Tell the user the number and get an explicit yes. `--video-model
   veo-3.1-fast-generate-preview` is cheaper.
4. **Clips.** `pipeline.py videos -o project --yes` (resumable; re-run to retry failures). Report any scene
   that failed, usually a safety-filter rejection: reword that scene's `video_prompt` and re-run with
   `--only N`.
5. **Voiceover.** `pipeline.py voiceover -o project --voice VOICE_ID`. Writes `voiceover.mp3` and
   `timings.json` (start/end per scene). Ask them to listen before assembling; redo with `--force`.
6. **Rough cut.** `pipeline.py assemble -o project [--music track.mp3]`. Each clip is trimmed, slowed
   (max x1.25) or last-frame-held to match its paragraph's narration. Outputs `final.mp4`, `captions.srt`
   and `assembly_report.txt`. Read the report to the user (scenes slowed/held/skipped).

`pipeline.py auto --topic "..." --minutes N -o project --voice ID` chains all of it; use
`--stop-after plan|images|videos|voiceover` to keep the gates above. `--dry-run` shows what would run.

## Alternatives and manual routes
- The user already has prompts from ChatGPT: paste them into a file and use `pipeline.py parse` / `run`
  (formats in `references/example_prompts.txt`).
- Spend Flow credits instead of paying for the Veo API: after `images`, use `export-swissmarley`,
  `export-ffroliva`, `export-flow-mcp` or `export-flow`. Read `references/flow-backends.md` first, including
  its caveats (these tools automate Flow's web UI, may break, and may conflict with Google's terms).
  Put the downloaded clips in `project/clips_flow/clip_001.mp4 ...` and continue from `voiceover`.
- A different master prompt or style: `--master-prompt their_file.md` (default
  `references/house-style.md`, editable).

## Hand-off: what remains manual
CapCut polish (effects, sound design, music mixing), uploading `thumbnail.png`, and pasting the title,
description and tags from `project/seo.md`. Say so at the end; don't claim the video is publish-ready.

## Facts to keep straight
- Veo requires 8-second clips when an end frame is given; assembly retimes them to the narration.
- The last clip has no next still, so it uses a start frame only.
- Look cards keep characters consistent only if they are pasted into the prompts; check a few prompts
  that mention a named character actually contain the card text.
- Re-running any stage skips files that already exist; `--force` regenerates.
- Veo and ElevenLabs bill per use; Gemini image/text calls are cheap by comparison. Prices change, so
  quote the tool's own estimate, not a remembered number.
- Tests: `pytest <skill-dir>/tests` (no network or keys needed).
