# Using your Flow account instead of the Veo API
These drive Google Flow with *your* account and credits instead of paying for the Veo API.
All take the same input: the stills from `images`, then an `export-*` command. Clip N always
starts on image N and ends on image N+1; the last clip has a start frame only.

```bash
python scripts/pipeline.py images prompts.txt -o my_video     # stills still come from the Gemini API (cheap)
python scripts/pipeline.py export-swissmarley -o my_video     # or export-ffroliva / export-flow-mcp / export-flow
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

