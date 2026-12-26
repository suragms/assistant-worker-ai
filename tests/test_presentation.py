"""A presentation from an outline: a real .pptx that never replaces a file."""
import pytest

from actions.documents import handle
from core import legacy_policy
from core.agents import registry
from core.documents import export, extract

OUTLINE = """# Shop app
A technical overview

## Architecture
- PyQt6 window
- SQLite store

## Next steps
""" + "\n".join(f"- item {n}" for n in range(1, 16))


def test_an_outline_becomes_slides_that_can_be_read_back(tmp_path):
    target = export.save(OUTLINE, "Shop app", "pptx", tmp_path)
    slides = [s.text for s in extract.read(target).sections]
    assert target.suffix == ".pptx" and len(slides) == 5  # title, architecture, next steps in three
    assert "A technical overview" in slides[0] and "SQLite store" in slides[1]
    assert "item 15" in slides[4] and "Next steps" in slides[4]
    assert export.save(OUTLINE, "Shop app", "pptx", tmp_path) != target


def test_the_tool_saves_it_without_sharing_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(export, "folder", lambda: tmp_path)
    said = handle({"action": "present", "title": "Shop", "content": OUTLINE})
    assert said.startswith("Saved") and list(tmp_path.glob("Shop-*.pptx"))
    assert handle({"action": "present", "content": "  "}).startswith("Say what")
    assert registry.may("planning", "documents", {"action": "present"})
    assert legacy_policy.guarded_call("documents", {"action": "present"}, lambda: "ran") == "ran"


@pytest.mark.parametrize("outline", ["no headings at all", "## Only a section"])
def test_any_outline_gives_at_least_a_title_slide(outline, tmp_path):
    assert extract.read(export.save(outline, "T", "pptx", tmp_path)).sections


def test_a_recording_is_transcribed_then_summarised(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from actions import file_processor
    from core import llm_task
    sound = tmp_path / "meeting.mp3"
    sound.write_bytes(b"ID3")
    heard = SimpleNamespace(generate_content=lambda content: SimpleNamespace(text="Ana sends the report Friday."))
    monkeypatch.setattr(file_processor, "_gemini_client", lambda *a: heard)
    asked = {}
    monkeypatch.setattr(llm_task, "ask", lambda prompt, **k: asked.setdefault("prompt", prompt) and
                        SimpleNamespace(text="Ana: report by Friday."))
    assert file_processor._process_audio(sound, "summarize", {}) == "Ana: report by Friday."
    assert "OUTSIDE DATA" in asked["prompt"] and "Ana sends the report" in asked["prompt"]
    assert not list(tmp_path.glob("*transcript*")), "a summary leaves no transcript file behind"


def test_a_silent_recording_is_not_summarised(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from actions import file_processor
    from core import llm_task
    sound = tmp_path / "silence.mp3"
    sound.write_bytes(b"ID3")
    nothing = SimpleNamespace(generate_content=lambda content: SimpleNamespace(text="  "))
    monkeypatch.setattr(file_processor, "_gemini_client", lambda *a: nothing)
    monkeypatch.setattr(llm_task, "ask", lambda *a, **k: pytest.fail("there was nothing to summarise"))
    assert file_processor._process_audio(sound, "summarize", {}) == "No speech was heard in the recording."
