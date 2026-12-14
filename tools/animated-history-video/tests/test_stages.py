import base64, json, re, subprocess, sys, types as pytypes
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import assemble, pipeline, plan, voice  # noqa: E402
import storyboard as sbmod  # noqa: E402

FF = ["ffmpeg", "-y", "-loglevel", "error"]


def ff(*args):
    subprocess.run([*FF, *args], check=True)


# ------------------------------------------------------------------ plan
class FakeGemini:
    """Routes by prompt text, like a very small model."""
    def __init__(self, bad_first_script=False):
        self.models = pytypes.SimpleNamespace(generate_content=self.gc)
        self.calls = []
        self.bad_first_script = bad_first_script
        self.script_calls = 0

    def gc(self, model, contents, config):
        self.calls.append(contents)
        txt = lambda s: pytypes.SimpleNamespace(text=s)  # noqa: E731
        if "look cards" in contents.lower() and "Create the character" in contents:
            return txt(json.dumps([{"name": "Aldric", "card": "A stocky man with a bulbous rosy nose."}]))
        if "image prompt and an animation" in contents:
            ns = [int(x) for x in re.findall(r"^§(\d+) ", contents, re.M)]
            return txt(json.dumps([{"n": n, "shot": f"shot{n}", "image_prompt": f"Aldric in scene {n}.",
                                    "video_prompt": f"Slow push-in {n}."} for n in ns]))
        if "thumbnail image prompt" in contents:
            return txt(json.dumps({"thumbnail_prompt": "BIG TEXT thumbnail", "title": "A Title",
                                   "description": "Desc", "tags": ["a", "b"]}))
        if "Generate 10 viral" in contents:
            return txt(json.dumps([{"title": f"Idea {i}", "hook": "h"} for i in range(10)]))
        self.script_calls += 1
        words = 60 if (self.bad_first_script and self.script_calls == 1) else 28
        return txt("\n".join(f"§{i} " + " ".join(["word"] * words) for i in range(1, 7)))


def test_plan_builds_complete_storyboard(tmp_path):
    fake = FakeGemini()
    sb = plan.run_plan(fake, tmp_path, "Topic X", 1)
    assert len(sb.scenes) == 6
    s = sb.scenes[3]
    assert s.image_prompt.startswith("Aldric in scene 3.") and s.image_prompt.endswith("NOT anime.")  # style tag forced
    assert "NO morphing" in s.video_prompt and len(s.script_line.split()) == 28
    assert sb.thumbnail_prompt == "BIG TEXT thumbnail"
    for f in ("script.txt", "look_cards.json", "seo.md", "storyboard.json"):
        assert (tmp_path / f).exists()
    # round-trips through the loader the other stages use
    assert len(sbmod.load([tmp_path / "storyboard.json"]).scenes) == 6


def test_plan_asks_for_revision_when_script_is_off_target(tmp_path):
    fake = FakeGemini(bad_first_script=True)   # 6*60=360 words vs 165 target
    plan.run_plan(fake, tmp_path, "Topic X", 1)
    assert fake.script_calls == 2


def test_plan_fails_loudly_if_model_skips_a_paragraph(tmp_path):
    fake = FakeGemini()
    orig = fake.gc
    def drop(model, contents, config):
        r = orig(model, contents, config)
        if "image prompt and an animation" in contents:
            items = json.loads(r.text)[:-1]
            return pytypes.SimpleNamespace(text=json.dumps(items))
        return r
    fake.models.generate_content = drop
    with pytest.raises(RuntimeError, match="did not return prompts"):
        plan.run_plan(fake, tmp_path, "T", 1)


def test_parse_script_and_keeps_style_tag_idempotent():
    assert plan.parse_script("§1 Hello there.\n§2 Second one.\nnoise") == ["Hello there.", "Second one.\nnoise".replace("\n", " ")]
    once = plan.ensure_suffix("x", plan.STYLE_TAG)
    assert plan.ensure_suffix(once, plan.STYLE_TAG) == once


# ------------------------------------------------------------------ voice
def test_chunking_respects_limit_and_order():
    chunks = voice.chunk_paragraphs(["a" * 50] * 7, 120)
    assert chunks == [[0, 1], [2, 3], [4, 5], [6]]


def test_voiceover_offsets_and_scene_timings(tmp_path, monkeypatch):
    paras = ["First paragraph here. It has two sentences.", "Second paragraph.", "Third one is here.", "Fourth and last."]
    PER = 0.02  # seconds per character

    def fake_request(url, body=None):
        text = body["text"]
        mp3 = tmp_path / "gen.mp3"
        ff("-f", "lavfi", "-i", f"sine=frequency=300:duration={len(text) * PER}", "-c:a", "libmp3lame", str(mp3))
        st = [i * PER for i in range(len(text))]
        return {"audio_base64": base64.b64encode(mp3.read_bytes()).decode(),
                "alignment": {"characters": list(text), "character_start_times_seconds": st,
                              "character_end_times_seconds": [s + PER for s in st]}}
    monkeypatch.setattr(voice, "_request", fake_request)
    t = voice.synthesize(paras, "VID", "m", 45, tmp_path / "w")
    assert len(t["files"]) == 3                                   # 45-char limit forces 3 chunks
    starts = [r["start"] for r in sorted(t["scenes"], key=lambda r: r["index"])]
    assert starts == sorted(starts) and starts[0] == pytest.approx(0, abs=0.01)
    # chunk 2 begins after chunk 1's real audio length (offset applied)
    first_chunk_len = len(paras[0]) * PER + 0.0
    assert starts[1] > first_chunk_len * 0.9
    assert len(t["sentences"]) >= 5 and all(s["end"] > s["start"] for s in t["sentences"])


def test_voiceover_requires_voice(tmp_path):
    sb = sbmod.Storyboard(); sb.scene(1).script_line = "hello"
    a = pytypes.SimpleNamespace(voice=None, out=str(tmp_path))
    with pytest.raises(SystemExit):
        voice.cmd_voiceover(a, sb)


# ------------------------------------------------------------------ assemble
def test_plan_clip_math():
    assert assemble.plan_clip(8, 5, 1.25) == (1.0, 0.0)                 # trim
    slow, hold = assemble.plan_clip(8, 9, 1.25)
    assert slow == pytest.approx(1.125) and hold == 0                    # slow only
    slow, hold = assemble.plan_clip(8, 12, 1.25)
    assert slow == 1.25 and hold == pytest.approx(2.0)                   # slow, then hold


def test_assemble_end_to_end_with_real_ffmpeg(tmp_path):
    root = tmp_path
    (root / "clips").mkdir(); (root / "images").mkdir()
    for n in (1, 2):
        ff("-f", "lavfi", "-i", "testsrc=size=640x360:rate=24:duration=2", "-pix_fmt", "yuv420p",
           str(root / "clips" / f"clip_{n:03d}.mp4"))
    ff("-f", "lavfi", "-i", "color=c=red:s=640x360:d=1", "-frames:v", "1", str(root / "images" / "scene_003.png"))
    ff("-f", "lavfi", "-i", "sine=frequency=440:duration=7", "-c:a", "libmp3lame", str(root / "voiceover.mp3"))
    (root / "timings.json").write_text(json.dumps({
        "total": 7.0,
        "scenes": [{"n": 1, "start": 0, "end": 3.0}, {"n": 2, "start": 3.0, "end": 4.2},
                   {"n": 3, "start": 4.2, "end": 7.0}],      # scene 3 has no clip -> still
        "sentences": [{"text": "Hello.", "start": 0.0, "end": 1.5}, {"text": "World.", "start": 1.5, "end": 3.0}]}))
    a = pytypes.SimpleNamespace(out=str(root), max_slow=1.25, music=None, music_volume=0.1)
    assemble.cmd_assemble(a, sbmod.Storyboard())
    from common import duration
    assert duration(root / "final.mp4") == pytest.approx(7.0, abs=0.15)
    report = (root / "assembly_report.txt").read_text()
    assert "slowed" in report and "hold" in report and "Ken Burns" in report
    srt = (root / "captions.srt").read_text()
    assert "00:00:01,500 --> 00:00:03,000" in srt
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                            "-of", "csv=p=0", str(root / "final.mp4")], capture_output=True, text=True).stdout
    assert "video,1920,1080" in probe and "audio" in probe


# ------------------------------------------------------------------ auto (everything wired together)
def test_auto_topic_to_final_mp4(tmp_path, monkeypatch):
    src_clip = tmp_path / "src.mp4"
    ff("-f", "lavfi", "-i", "testsrc=size=640x360:rate=24:duration=8", "-pix_fmt", "yuv420p", str(src_clip))
    fake = FakeGemini()
    text_gc = fake.gc
    video_calls = []

    def gc(model, contents, config):               # image requests carry response_modalities
        if getattr(config, "response_modalities", None):
            part = pytypes.SimpleNamespace(inline_data=pytypes.SimpleNamespace(data=b"\x89PNG-fake"))
            return pytypes.SimpleNamespace(candidates=[pytypes.SimpleNamespace(
                content=pytypes.SimpleNamespace(parts=[part]))])
        return text_gc(model, contents, config)

    def gv(model, prompt, image, config):
        video_calls.append(config.last_frame is not None)
        v = pytypes.SimpleNamespace(save=lambda p: Path(p).write_bytes(src_clip.read_bytes()))
        op = pytypes.SimpleNamespace(done=True, error=None, response=pytypes.SimpleNamespace(
            generated_videos=[pytypes.SimpleNamespace(video=v)]))
        return op
    fake.models = pytypes.SimpleNamespace(generate_content=gc, generate_videos=gv)
    fake.files = pytypes.SimpleNamespace(download=lambda file: None)

    PER = 0.03
    def fake_request(url, body=None):
        text = body["text"]; mp3 = tmp_path / "gen.mp3"
        ff("-f", "lavfi", "-i", f"sine=frequency=300:duration={len(text) * PER}", "-c:a", "libmp3lame", str(mp3))
        st = [i * PER for i in range(len(text))]
        return {"audio_base64": base64.b64encode(mp3.read_bytes()).decode(),
                "alignment": {"characters": list(text), "character_start_times_seconds": st,
                              "character_end_times_seconds": [s + PER for s in st]}}
    monkeypatch.setattr(voice, "_request", fake_request)
    monkeypatch.setattr(pipeline, "client", lambda: fake)
    out = tmp_path / "proj"
    monkeypatch.setattr(sys, "argv", ["pipeline.py", "auto", "--topic", "Test topic", "--minutes", "1",
                                      "-o", str(out), "--voice", "VID", "--yes"])
    pipeline.main()
    assert (out / "final.mp4").exists() and (out / "captions.srt").exists() and (out / "seo.md").exists()
    assert sorted(p.name for p in (out / "clips").iterdir()) == [f"clip_{i:03d}.mp4" for i in range(1, 7)]
    assert sorted(video_calls) == [False] + [True] * 5   # 5 chained end frames, last clip start-only
    from common import duration
    assert duration(out / "final.mp4") == pytest.approx(duration(out / "voiceover.mp3"), abs=0.3)


def test_videos_refuse_to_spend_without_yes_when_not_interactive(tmp_path, monkeypatch):
    txt = tmp_path / "p.txt"
    txt.write_text('IMAGE 1\nImage Prompt: "a"\nVIDEO CLIP 1\nAnimation Prompt: "m"\n')
    out = tmp_path / "proj"; (out / "images").mkdir(parents=True); (out / "images" / "scene_001.png").write_bytes(b"x")
    called = []
    monkeypatch.setattr(pipeline, "client", lambda: called.append(1))
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys, "argv", ["pipeline.py", "videos", str(txt), "-o", str(out)])
    with pytest.raises(SystemExit, match="--yes"):
        pipeline.main()
    assert called == []                      # never even created the paid client
