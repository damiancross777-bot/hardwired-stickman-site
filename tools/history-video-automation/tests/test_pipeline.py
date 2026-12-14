import sys, types as pytypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pipeline  # noqa: E402

EX = Path(__file__).resolve().parent.parent / "example_prompts.txt"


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
