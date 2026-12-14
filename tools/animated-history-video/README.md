# Animated History Video: topic to rough cut

One pipeline that automates the workflow from the "faceless AI history channel" tutorial
(ChatGPT script and prompts, Flow/Krea stills, first/last-frame clips, ElevenLabs voice, CapCut):

```
topic ──> script + look cards + image/animation prompts ──> stills ──> clips ──> voiceover ──> rough cut
        (Gemini, web-grounded)                         (Gemini image) (Veo 3.1) (ElevenLabs)   (FFmpeg)
```

You get `final.mp4` (clips fitted to the narration), `captions.srt`, `thumbnail.png` and `seo.md`
(title, description, tags). The CapCut polish stays yours.

## Install
**Claude Code (skill):** copy this folder to `~/.claude/skills/animated-history-video/`
(or run `./install.sh` on macOS/Linux, `./install.ps1` on Windows). Then ask Claude to
"make an animated history video about ...".
**Claude desktop / claude.ai:** Settings > Capabilities > Skills > upload `animated-history-video.zip`.
**Plain command line (no Claude needed):** it is just Python; see below.

Requirements: Python 3.10+, `pip install -r requirements.txt`, and FFmpeg
(`brew install ffmpeg` / `winget install Gyan.FFmpeg` / `apt install ffmpeg`).

## Keys (never commit them)
Copy `.env.example` to `.env` in the folder you work in, or export the variables.
- `GEMINI_API_KEY`: https://aistudio.google.com/apikey (billing enabled for Veo)
- `ELEVENLABS_API_KEY`: https://elevenlabs.io/app/settings/api-keys

## Command line
```bash
python scripts/pipeline.py ideas     -o project --minutes 5          # 10 topic ideas
python scripts/pipeline.py plan      -o project --pick 3 --minutes 5 # script, look cards, prompts, SEO
python scripts/pipeline.py images    -o project                      # stills (+ thumbnail). Review them!
python scripts/pipeline.py videos    -o project --dry-run            # clip count + approximate cost
python scripts/pipeline.py videos    -o project --yes
python scripts/pipeline.py voices                                    # find a voice id
python scripts/pipeline.py voiceover -o project --voice VOICE_ID
python scripts/pipeline.py assemble  -o project --music bed.mp3
# or all at once, pausing for your approval before the paid steps:
python scripts/pipeline.py auto --topic "The Mongol Empire" --minutes 5 -o project --voice VOICE_ID
```
Every stage is resumable (finished files are skipped; `--force` redoes them, `--only 4 5` targets scenes).

## What it does for each step
| Step | Detail |
|---|---|
| plan | Researches with Google Search grounding, writes a § numbered script (15-40 word paragraphs), asks for a rewrite if the length is off target, writes look cards, then image and animation prompts in batches (style tag enforced in code), plus thumbnail prompt and SEO package. |
| images | One 16:9 still per paragraph, in parallel. |
| videos | Clip N starts on still N and ends on still N+1 (Veo 3.1 first/last frame); last clip start-only. |
| voiceover | ElevenLabs with timestamps; long scripts are chunked with neighbouring-text context for consistent delivery; yields per-scene start/end times. |
| assemble | Per scene: trim if the clip is longer than the narration, slow (max x1.25) then hold the last frame if shorter, Ken Burns on the still if a clip is missing. Sentence-level `captions.srt`. |

## What is and isn't verified
- 22 automated tests, including a full topic-to-`final.mp4` run with fake Gemini/Veo/ElevenLabs servers and
  real FFmpeg. They need no keys or network: `python -m pytest tests`.
- **Not yet run against the live Gemini, Veo or ElevenLabs APIs.** Model names and parameters change;
  try a 1-minute video first. Overrides: `TEXT_MODEL`, `IMAGE_MODEL`, `VIDEO_MODEL`, `ELEVEN_MODEL`.
- Veo needs 8 s clips when an end frame is used; assembly retimes them. Safety filters can reject a
  scene; reword it and re-run with `--only N`.
- Prices are per use (Veo per second, ElevenLabs per character). Always `--dry-run` first.

## Using your Flow account instead of the Veo API
See `references/flow-backends.md` (exporters for four third-party tools, with caveats).

## Style guide
`references/house-style.md` is the editable default "master prompt" (visual style, bans, narration
voice, shot variety, thumbnail formula). Swap in your own with `--master-prompt`.

## Credit
The workflow is based on the process shown in the "96K Subscribers With Just 19 Videos" tutorial by
AI Mask Man. The style guide here was written from scratch for this tool, and the third-party Flow tools
are linked, not bundled.
