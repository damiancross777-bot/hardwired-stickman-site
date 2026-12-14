import sys, types as pytypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import pipeline  # noqa: E402

EX = Path(__file__).resolve().parent.parent / "references" / "example_prompts.txt"


class FakeOp:
    done = True; error = None
    def __init__(self):
        v = pytypes.SimpleNamespace(save=lambda p: Path(p).write_bytes(b"mp4"))
        self.response = pytypes.SimpleNamespace(generated_videos=[pytypes.SimpleNamespace(video=v)])


class FakeClient:
    def __init__(self):
        self.video_calls = []
        self.models = pytypes.SimpleNamespace(generate_content=self.gc, generate_videos=self.gv)
        self.files = pytypes.SimpleNamespace(download=lambda file: None)
    def gc(self, model, contents, config):
        part = pytypes.SimpleNamespace(inline_data=pytypes.SimpleNamespace(data=b"\x89PNG" + contents[0].encode()))
        return pytypes.SimpleNamespace(candidates=[pytypes.SimpleNamespace(content=pytypes.SimpleNamespace(parts=[part]))])
    def gv(self, model, prompt, image, config):
        self.video_calls.append((prompt, image.image_bytes, config.last_frame, config.duration_seconds))
        return FakeOp()


def test_full_run_wires_start_and_end_frames(tmp_path, monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(pipeline, "client", lambda: fake)
    monkeypatch.setattr(sys, "argv", ["pipeline.py", "run", str(EX), "-o", str(tmp_path), "--yes"])
    pipeline.main()
    imgs = sorted(p.name for p in (tmp_path / "images").iterdir())
    assert imgs == ["scene_001.png", "scene_002.png", "thumbnail.png"]
    assert sorted(p.name for p in (tmp_path / "clips").iterdir()) == ["clip_001.mp4", "clip_002.mp4"]
    by_prompt = {c[0][:10]: c for c in fake.video_calls}
    c1, c2 = by_prompt["Slow push-"], by_prompt["Slow pan l"]
    assert c1[2] is not None and c1[3] == 8                       # clip 1: end frame = image 2, 8s
    assert c1[1] == (tmp_path / "images/scene_001.png").read_bytes()
    assert c1[2].image_bytes == (tmp_path / "images/scene_002.png").read_bytes()
    assert c2[2] is None                                          # last clip: start frame only


def test_resume_skips_existing(tmp_path, monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(pipeline, "client", lambda: fake)
    argv = ["pipeline.py", "run", str(EX), "-o", str(tmp_path), "--yes"]
    monkeypatch.setattr(sys, "argv", argv); pipeline.main()
    n = len(fake.video_calls)
    monkeypatch.setattr(sys, "argv", argv); pipeline.main()
    assert len(fake.video_calls) == n


def test_export_flow_pairs_frames_for_extension(tmp_path, monkeypatch):
    # three scenes so a middle image is reused as both an end and a start frame
    txt = tmp_path / "p.txt"
    txt.write_text("".join(
        f'IMAGE {n}\nImage Prompt: "img{n}"\nVIDEO CLIP {n}\nAnimation Prompt: "move{n}"\n' for n in (1, 2, 3)))
    out = tmp_path / "proj"; (out / "images").mkdir(parents=True)
    for n in (1, 2, 3):
        (out / "images" / f"scene_{n:03d}.png").write_bytes(bytes([n]))
    monkeypatch.setattr(sys, "argv", ["pipeline.py", "export-flow", str(txt), "-o", str(out)])
    pipeline.main()
    fx = out / "flow_export"
    names = sorted(p.name for p in (fx / "frames").iterdir())
    assert names == ["001a_scene_001.png", "001b_scene_002.png", "002a_scene_002.png",
                     "002b_scene_003.png", "003a_scene_003.png"]
    assert (fx / "prompts.txt").read_text().split("\n\n") == ["move1", "move2", "move3\n"]


def _project(tmp_path, n=3):
    txt = tmp_path / "p.txt"
    txt.write_text("".join(f'IMAGE {i}\nImage Prompt: "i{i}"\nVIDEO CLIP {i}\nAnimation Prompt: "move {i}"\n'
                           for i in range(1, n + 1)))
    out = tmp_path / "proj"; (out / "images").mkdir(parents=True)
    for i in range(1, n + 1):
        (out / "images" / f"scene_{i:03d}.png").write_bytes(b"x")
    return txt, out


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["pipeline.py", *argv]); pipeline.main()


def test_export_swissmarley_yaml(tmp_path, monkeypatch):
    txt, out = _project(tmp_path)
    _run(monkeypatch, "export-swissmarley", str(txt), "-o", str(out), "--flow-project", "My Proj")
    y = (out / "flow_export_swissmarley" / "pipeline.yaml").read_text()
    assert y.count("type: video") == 3 and y.count("endFrame:") == 2   # last clip: start frame only
    assert 'project: "My Proj"' in y and "duration: 8" in y
    assert f'startFrame: "{out.resolve()}/images/scene_002.png"' in y


def test_export_ffroliva_script_skips_existing_and_quotes(tmp_path, monkeypatch):
    txt, out = _project(tmp_path)
    _run(monkeypatch, "export-ffroliva", str(txt), "-o", str(out), "--max-credits", "20")
    sh = (out / "flow_export_ffroliva" / "run_gflow.sh").read_text()
    assert sh.count("gflow video i2v") == 3 and sh.count("--end-frame") == 2
    assert "--max-credits 20" in sh and "[ -f " in sh


def test_export_flow_mcp_payload_uses_only_schema_fields(tmp_path, monkeypatch):
    txt, out = _project(tmp_path)
    _run(monkeypatch, "export-flow-mcp", str(txt), "-o", str(out))
    import json
    pay = json.loads((out / "flow_export_flow_mcp" / "flow_generate.json").read_text())
    allowed = {"prompt", "type", "model", "aspect_ratio", "duration", "resolution", "max_credits", "variants",
               "first_frame", "last_frame"}  # subset of GTAI-1/flow-mcp sceneSchema (src/core.ts)
    assert all(set(s) <= allowed for s in pay["scenes"])
    assert "last_frame" not in pay["scenes"][-1] and pay["scenes"][0]["first_frame"].startswith("/")


def test_exporters_refuse_when_images_missing(tmp_path, monkeypatch):
    import pytest
    txt, out = _project(tmp_path)
    (out / "images" / "scene_002.png").unlink()
    with pytest.raises(SystemExit):
        _run(monkeypatch, "export-swissmarley", str(txt), "-o", str(out))
