"""Feedback is kept, sorted and turned into preferences only when the user approves them."""
import pytest

from core import feedback, legacy_policy
from core.providers import context


@pytest.mark.parametrize("text, rating, kind", [
    ("That answer was wrong, the meeting is on Friday", -1, "correction"),
    ("Please keep answers shorter", 0, "style"),
    ("The morning workflow failed again", -1, "workflow"),
    ("You should have used the research agent", -1, "agent"),
    ("Do not open Chrome, use the file search tool", -1, "tool"),
    ("Great, exactly what I needed", 1, "quality"),
])
def test_feedback_is_sorted(text, rating, kind):
    assert feedback.record(text, rating)["kind"] == kind


def test_secrets_and_empty_feedback_are_not_kept():
    assert feedback.record("my password is hunter2") is None
    assert feedback.record("   ") is None
    assert feedback.propose("remember token=abcd1234abcd1234") is None
    assert feedback.history() == [] and feedback.preferences() == []


def test_a_proposed_preference_does_nothing_until_approved():
    made = feedback.propose("Answer in short sentences")
    assert made["status"] == "pending" and feedback.for_prompt() == ""
    assert "short sentences" not in context.build({}, {})
    assert feedback.approve(made["id"])
    assert "Answer in short sentences" in feedback.for_prompt()
    assert "Answer in short sentences" in context.build({}, {})
    assert feedback.remove(made["id"]) and feedback.for_prompt() == ""


def test_saying_it_again_raises_how_often_not_how_many():
    first = feedback.propose("Use bullet points.")
    again = feedback.propose("use bullet points")
    assert again["id"] == first["id"] and again["times"] == 2 and len(feedback.preferences()) == 1


def test_a_rejected_preference_is_not_proposed_back():
    made = feedback.propose("Always reply in French")
    feedback.reject(made["id"])
    assert feedback.propose("always reply in french")["status"] == "rejected" and feedback.for_prompt() == ""


def test_the_model_has_no_way_to_approve():
    from actions.feedback import TOOL, handle
    assert TOOL["parameters"]["properties"]["action"]["enum"] == ["record", "list"]
    said = handle({"action": "record", "text": "Too long", "preference": "Be brief"})
    assert "approve" in said.lower()
    made = feedback.preferences()[0]
    handle({"action": "approve", "id": made["id"]})
    assert feedback.preferences()[0]["status"] == "pending"
    assert legacy_policy.guarded_call("feedback", {"action": "record", "text": "ok"}, lambda: "ran") == "ran"


def test_what_happened_to_agents_is_counted():
    feedback.outcome("research", True)
    feedback.outcome("research", False)
    feedback.outcome("research", True)
    assert feedback.outcomes() == {"research": {"done": 2, "failed": 1}}


def test_forgetting_everything_forgets_feedback(monkeypatch, tmp_path):
    from memory import memory_manager
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "m.json")
    feedback.approve(feedback.propose("Be brief")["id"])
    memory_manager.forget_all()
    assert feedback.preferences() == []
