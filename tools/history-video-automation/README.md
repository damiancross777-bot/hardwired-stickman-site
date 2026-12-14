# History-video automation (stills + first/last-frame clips)

Replaces the manual loop in the tutorial: *generate image → download → rename →
upload start/end frame to Flow → paste animation prompt → generate → download*.

You still use ChatGPT (or any LLM) with the master prompt to get the script,
look cards, image prompts and animation prompts. This tool does the rest.

## Why not drive the Flow website?
Google Flow has no public API. Scripting its UI with a browser bot is brittle
(breaks when the page changes), needs your logged-in session, and risks your
account. The same models are available through the Gemini API, which is stable
and parallelisable:

| Manual step                    | Automated with                                          |
|--------------------------------|---------------------------------------------------------|
| Image in Flow / Krea / Imagine | Gemini image model (`gemini-2.5-flash-image`, 16:9)     |
| Flow video, start+end frame    | Veo 3.1 `generate_videos(image=start, last_frame=end)`  |
| Rename / download              | `images/scene_001.png`, `clips/clip_001.mp4` ...        |

**Tradeoff:** the API is billed per use (Veo is billed per second of video), not
covered by a Flow subscription/credits. Always run `--dry-run` first.

## Setup
```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...        # https://aistudio.google.com/apikey (billing enabled for Veo)
```

## Use
1. Run the master prompt in ChatGPT as in the video. Answer `skip` when it offers
   to generate images itself. Keep typing `next` until it has produced **all**
   image prompts, then all video prompts, then the thumbnail prompt.
2. Paste ChatGPT's output as-is (markdown and all) into `prompts.txt`. Batches can
   be appended or split across several files. See `example_prompts.txt`.
3. ```bash
   python pipeline.py run prompts.txt -o my_video --dry-run   # parse + cost estimate, spends nothing
   python pipeline.py images prompts.txt -o my_video          # review the stills first
   python pipeline.py videos -o my_video                      # then animate (asks before spending)
   ```
   Or `run` for both. Output: `my_video/images/`, `my_video/clips/`, `my_video/storyboard.json`.

Useful flags: `--only 4 5` redo specific scenes (with `--force` to overwrite),
`--video-model veo-3.1-fast-generate-preview` (cheaper), `--resolution 1080p`,
`--keep-audio` (Veo audio is off by default since you add a voiceover),
`--workers` / `--video-workers` for parallelism.

Re-running is safe: finished files are skipped, so failures resume where they stopped.

## Behaviour to know
- Clip *N* starts on image *N* and ends on image *N+1*, exactly as in the video.
  The last clip has no next image, so it uses a start frame only.
- Veo requires 8-second clips when a last frame is supplied; those clips are 8s
  regardless of the `Duration:` in the prompt. Trim in CapCut.
- Model names change often. Override with `IMAGE_MODEL` / `VIDEO_MODEL` env vars
  or the flags. Cost figures in the estimate are approximate; check Google's pricing page.
- Safety filters can reject a scene (battles, etc.). That scene is reported as failed
  and the rest continue; reword its prompt and re-run.
- Not yet verified against the live API (no key was available when this was written);
  the logic is covered by tests using a fake client. Try 1-2 scenes first (`--only 1 2`).

## Tests
`pip install pytest && python -m pytest tests`
