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

## Option B: use your Flow account instead of the API (4 back-ends)
These drive Google Flow with *your* account and credits instead of paying for the Veo API.
All take the same input: the stills from `images`, then an `export-*` command. Clip N always
starts on image N and ends on image N+1; the last clip has a start frame only.

```bash
python pipeline.py images prompts.txt -o my_video     # stills still come from the Gemini API (cheap)
python pipeline.py export-swissmarley -o my_video     # or export-ffroliva / export-flow-mcp / export-flow
```
Shared flags: `--flow-project NAME`, `--flow-model LABEL` (as that tool names it; omit for Flow's
default), `--flow-duration 8`, `--max-credits N`.

| Command | Tool | How you run it | Notes |
|---|---|---|---|
| `export-swissmarley` | [swissmarley/gflow-cli](https://github.com/swissmarley/gflow-cli) (Node, MIT) | `gflow batch pipeline.yaml` | **Recommended.** Drives your own logged-in Chrome through Flow's normal UI; frames mode is built in. YAML checked against the tool's own schema. |
| `export-ffroliva` | [ffroliva/gflow-cli](https://github.com/ffroliva/gflow-cli) (Python, MIT) | `bash run_gflow.sh` | Most featureful, but calls Google's **private, undocumented API** (its own DISCLAIMER says access can be revoked). End-frame clips open a visible browser. Flags checked against the real CLI. Skips clips already made. |
| `export-flow-mcp` | [GTAI-1/flow-mcp](https://github.com/GTAI-1/flow-mcp) (Node, ISC) | paste `ask_claude.txt` into Claude with flow-mcp connected | Claude calls `flow_generate` with the exported payload. Also has free Flow-Agent image batches, narration and assembly. |
| `export-flow` | [Shivanshu85/Google-Flow-Automation](https://github.com/Shivanshu85/Google-Flow-Automation) (Chrome extension) | upload `frames/` + `prompts.txt` in the side panel | Each frame is written twice as adjacent pairs (`001a`,`001b`,`002a`...) because the extension assigns images two per prompt in sorted order. See `flow_export/README.txt`. |

Reviewed and not used: [MuazAshraf/flow_automation_tool](https://github.com/MuazAshraf/flow_automation_tool)
(VeoFlow). Its frames mode pauses for you to add the first frame by hand and has no end-frame support.

Caveats for all of Option B:
- They automate Flow's web surface, so they break when Google changes it, need your signed-in
  session, and may conflict with Google Labs' terms. ffroliva's tool documents that it does not hide from Google.
- Credits are spent per clip. Run the first clip alone before the batch.
- Nothing here has been run against live Flow (no account in the build sandbox). What *was* checked:
  the swissmarley YAML parses under its real zod schema, the ffroliva flags are accepted by its real
  CLI parser, and the flow-mcp payload uses only fields in its scene schema.
- The third-party code is not vendored here; install each from its repo.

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
