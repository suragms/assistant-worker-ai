"""Every capability of every service, against realistic stand-in answers."""
from datetime import datetime

import pytest

from actions import services as tool
from core import legacy_policy
from core.integrations import manager
from core.integrations.services import _common
from core.untrusted import Failed
from tests import connector_replies, fake_services
from tests.connector_replies import CALLS


@pytest.fixture
def fake(monkeypatch):
    for account in manager.accounts():
        fake_services.connect(account)
    return connector_replies.stand_in(fake_services.install(monkeypatch))


@pytest.fixture
def screen():
    made = fake_services.Screen()
    yield made
    made.restore()


def test_every_capability_has_a_call_here():
    assert set(CALLS) == {f"{s.id}.{c}" for s in manager.services().values() for c in s.capabilities}


@pytest.mark.parametrize("name", sorted(CALLS))
def test_capability(fake, screen, name):
    service, operation = name.split(".")
    values, expected = CALLS[name]
    parameters = {"service": service, "action": operation, **values}
    said = legacy_policy.guarded_call("services", parameters, lambda: tool.handle(parameters))
    if manager.capability(service, operation).access == "write":
        assert said.startswith("[CONFIRMATION_PENDING]"), said
        assert not fake.changes(), "nothing is changed before the yes"
        assert screen.shown[0][1].strip()
        said = screen.answer(True)
        assert len(fake.changes()) == 1
    else:
        assert not fake.changes() and not screen.shown
    assert not isinstance(said, Failed) and expected in said, said


def test_drive_search_words_cannot_change_the_question_asked(fake):
    manager.execute("google_drive", "search", {"query": "a' or name contains 'b\\"})
    words = "a\\' or name contains \\'b\\\\"  # every quote and backslash escaped
    assert fake.calls[0]["params"]["q"] == \
        f"trashed = false and (name contains '{words}' or fullText contains '{words}')"


@pytest.mark.parametrize("repo", ["o/..", "o/r/../../user", "o", "o/r?x=1", "../r"])
def test_a_repository_name_cannot_reach_another_address(fake, repo):
    with pytest.raises(manager.IntegrationError):
        manager.execute("github", "pulls", {"repo": repo})
    assert not fake.calls


def test_an_id_cannot_reach_another_address(fake):
    with pytest.raises(manager.IntegrationError):
        manager.execute("gmail", "read", {"id": ".."})
    assert not fake.calls
    with pytest.raises(manager.IntegrationError):
        manager.execute("gmail", "read", {"id": "../settings/filters"})
    assert fake.calls[0]["url"].endswith("/messages/..%2Fsettings%2Ffilters")


@pytest.mark.parametrize("to", ["dana", "a@b.example\nBcc: x@evil.example", "a@b.example?cc=x@evil.example", ""])
def test_mail_goes_only_to_real_addresses(fake, screen, to):
    parameters = {"service": "gmail", "action": "send", "to": to, "subject": "s", "body": "b"}
    said = legacy_policy.guarded_call("services", parameters, lambda: tool.handle(parameters))
    assert isinstance(said, Failed) and not screen.shown and not fake.changes()


def test_a_channel_wide_ping_is_written_out(fake, screen):
    parameters = {"service": "slack", "action": "post", "channel": "general", "body": "<!channel> <!here|here> hi"}
    legacy_policy.guarded_call("services", parameters, lambda: tool.handle(parameters))
    screen.answer(True)
    assert fake.sent("POST", "/chat.postMessage")[0]["json"]["text"] == "@channel @here hi"


def test_a_slack_refusal_inside_a_good_answer_is_an_error(fake, monkeypatch):
    fake.on("GET", "/conversations.list", {"ok": False, "error": "token_revoked"})
    monkeypatch.setattr(manager.notifications, "notify", lambda *a, **k: None)
    with pytest.raises(manager.IntegrationError) as caught:
        manager.execute("slack", "channels", {})
    assert caught.value.code == "expired" and manager.status("slack")["state"] == "needs attention"


def test_free_time_leaves_out_what_is_busy():
    day = datetime(2027, 1, 4)
    busy = [(day.replace(hour=10), day.replace(hour=11)), (day.replace(hour=10, minute=30), day.replace(hour=12))]
    text = _common.free_time(busy, day.replace(hour=0), day.replace(hour=23))
    assert text == "Mon 04 Jan: 09:00–10:00, 12:00–18:00"
