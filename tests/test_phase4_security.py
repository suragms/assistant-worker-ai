"""Findings of the Phase 4 security review, each pinned."""
import pytest

from actions import services as tool
from core import file_safety, legacy_policy, paths
from core.agents import orchestrator
from core.untrusted import Failed
from tests import connector_replies, fake_services


@pytest.fixture
def fake(monkeypatch):
    for account in ("google", "microsoft", "notion"):
        fake_services.connect(account)
    return connector_replies.stand_in(fake_services.install(monkeypatch))


@pytest.fixture
def screen():
    made = fake_services.Screen()
    yield made
    made.restore()


def call(**parameters):
    return legacy_policy.guarded_call("services", parameters, lambda: tool.handle(parameters))


@pytest.mark.parametrize("name", ["connections.json", "connections.damaged-1.json", "unfinished_runs.json",
                                  "Connections.json.tmp"])
def test_the_file_tools_cannot_read_sign_ins_or_saved_runs(name):
    assert file_safety.is_secret(paths.USER_DATA_DIR / name)
    assert not file_safety.is_secret(paths.USER_DATA_DIR / "planner.json")


@pytest.mark.parametrize("service", ["google_calendar", "outlook_calendar"])
def test_an_events_description_is_shown_before_it_is_sent(fake, screen, service):
    call(service=service, action="create", title="Sync", start="2027-01-05 10:00", body="Bring the figures",
         attendees="dana@example.com")
    assert "Bring the figures" in screen.shown[0][1]


@pytest.mark.parametrize("parameters", [{"action": "append", "id": "p1"},
                                        {"action": "create_page", "parent": "p1", "title": "T"}])
def test_text_too_long_to_send_whole_is_refused_not_cut(fake, screen, parameters):
    said = call(service="notion", body="line\n" * 101, **parameters)
    assert isinstance(said, Failed) and not screen.shown and not fake.changes()


@pytest.mark.parametrize("source", [
    ("services", "email", {"service": "gmail", "action": "search"}),
    ("productivity", "planning", {"action": "inbox"}),
    ("documents", "research", {"action": "ask"})])
@pytest.mark.parametrize("sink", [("web_search", {"query": "{{s1}}"}),
                                  ("research", {"action": "start", "question": "{{s1}}"})])
def test_private_results_do_not_go_into_a_web_search(source, sink):
    tool_name, agent, parameters = source
    steps = orchestrator.parse([{"id": "s1", "agent": agent, "tool": tool_name, "parameters": parameters},
                                {"id": "s2", "agent": "research", "tool": sink[0], "parameters": sink[1]}])
    assert any("web" in problem for problem in orchestrator.review(steps))


def test_private_results_stay_private_through_a_write_step():
    steps = orchestrator.parse([
        {"id": "s1", "agent": "email", "tool": "services", "parameters": {"service": "gmail", "action": "search"}},
        {"id": "s2", "agent": "email", "tool": "write", "parameters": {"instruction": "sum {{s1}}"}},
        {"id": "s3", "agent": "research", "tool": "web_search", "parameters": {"query": "{{s2}}"}}])
    assert any("web" in problem for problem in orchestrator.review(steps))


def test_a_web_result_may_still_feed_another_search():
    steps = orchestrator.parse([
        {"id": "s1", "agent": "research", "tool": "web_search", "parameters": {"query": "a"}},
        {"id": "s2", "agent": "research", "tool": "web_search", "parameters": {"query": "{{s1}}"}}])
    assert orchestrator.review(steps) == []
