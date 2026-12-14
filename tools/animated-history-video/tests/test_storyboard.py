import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import storyboard as sb  # noqa: E402

SAMPLE = Path(__file__).resolve().parent.parent / "references" / "example_prompts.txt"


def test_parses_images_videos_thumbnail():
    s = sb.parse_text(SAMPLE.read_text(encoding="utf-8"))
    assert [x.n for x in s.ordered()] == [1, 2]
    one = s.scenes[1]
    assert one.image_prompt.startswith("Extreme wide shot")
    assert one.image_prompt.endswith("NOT Pixar, NOT anime.")   # multi-line joined, quotes stripped
    assert "Should I generate" not in s.scenes[1].image_prompt
    assert "Should I generate" not in s.scenes[2].image_prompt
    assert one.video_prompt.startswith("Slow push-in") and one.video_prompt.endswith("NO morphing.")
    assert one.duration == 8 and s.scenes[2].duration == 7
    assert s.scenes[2].video_prompt == "Slow pan left across the camp, smoke drifting upward."
    assert s.thumbnail_prompt.startswith("Huge bold yellow text")


def test_roundtrip_json():
    s = sb.parse_text(SAMPLE.read_text(encoding="utf-8"))
    again = sb.Storyboard.from_json(s.to_json())
    assert again.to_json() == s.to_json()


def test_incremental_batches_merge():
    s = sb.Storyboard()
    sb.parse_text('IMAGE 1\nImage Prompt: "a"', s)
    sb.parse_text('IMAGE 2\nImage Prompt: "b"', s)
    sb.parse_text('VIDEO CLIP 1\nAnimation Prompt: "move"', s)
    assert s.scenes[1].image_prompt == "a" and s.scenes[1].video_prompt == "move"
    assert s.scenes[2].image_prompt == "b"


def test_prompt_content_characters_are_preserved():
    s = sb.parse_text('**IMAGE 1**\n**Image Prompt:** "scene_01 with *emphasis*, tag #7 and `code`"')
    assert s.scenes[1].image_prompt == "scene_01 with *emphasis*, tag #7 and `code`"
