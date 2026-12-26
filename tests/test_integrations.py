"""The framework every connector shares: sign-in, storage, permissions, approval, failures. The network is a stand-in."""
import base64
import hashlib
import json
import threading
import urllib.request
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from actions import services as tool
from core import legacy_policy, notifications
from core.app_logging import redact
from core.integrations import audit, http, manager, oauth, vault
from core.integrations.base import IntegrationError
from core.untrusted import Failed
from tests import fake_services
from tests.fake_services import Response, connect

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
MESSAGE = {"id": "m1", "threadId": "t1", "snippet": "Hello", "labelIds": ["UNREAD"], "payload": {"headers": [
    {"name": "From", "value": "Dana <dana@example.com>"}, {"name": "Subject", "value": "Interview"},
    {"name": "Message-ID", "value": "<abc@example.com>"}]}}


@pytest.fixture
def fake(monkeypatch):
    return fake_services.install(monkeypatch)


@pytest.fixture
def screen():
    made = fake_services.Screen()
    yield made
    made.restore()


def call(**parameters):
    return legacy_policy.guarded_call("services", parameters, lambda: tool.handle(parameters))


def browser(answer):
    """A browser that comes back with `answer` (a dict made from the sign-in address)."""
    def open_it(address):
        query = {k: v[0] for k, v in parse_qs(urlsplit(address).query).items()}
        opened.append(query)
        back = "&".join(f"{k}={v}" for k, v in answer(query).items())

        def come_back():
            try:
                urllib.request.urlopen(f"{query['redirect_uri']}/?{back}", timeout=5)
            except OSError:
                pass  # refused, or the listener has closed
        threading.Thread(target=come_back, daemon=True).start()
        return True
    opened = []
    open_it.opened = opened
    return open_it


def test_signing_in_uses_pkce_and_stores_the_sign_in(fake):
    fake.on("POST", "/token", {"access_token": "a1", "refresh_token": "r1", "expires_in": 3600,
                               "scope": "https://www.googleapis.com/auth/gmail.readonly"})
    fake.on("GET", "/profile", {"emailAddress": "me@example.com"})
    open_it = browser(lambda q: {"code": "c1", "state": q["state"]})
    who = manager.connect("google", {"gmail": "read"}, "oauth", client_id="id", client_secret="s",
                          open_browser=open_it)
    query = open_it.opened[0]
    sent = fake.sent("POST", "/token")[0]["data"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(sent["code_verifier"].encode()).digest()).rstrip(b"=")
    assert who == "me@example.com" and query["code_challenge"] == challenge.decode()
    assert query["redirect_uri"].startswith("http://127.0.0.1:")
    assert query["scope"] == "https://www.googleapis.com/auth/gmail.readonly"  # reading asks for no more
    assert manager.level("gmail") == "read" and manager.level("google_drive") == "off"


def test_a_sign_in_with_the_wrong_state_is_ignored(fake):
    with pytest.raises(IntegrationError, match="not finished"):
        oauth.sign_in(manager.accounts()["google"], "id", "s", ["x"], timeout=1,
                      open_browser=browser(lambda q: {"code": "stolen", "state": "other"}))
    assert not fake.calls


def test_permissions_not_given_are_not_assumed(fake):
    fake.on("POST", "/token", {"access_token": "a", "scope": "https://www.googleapis.com/auth/gmail.readonly"})
    with pytest.raises(IntegrationError, match="Not all permissions"):
        manager.connect("google", {"gmail": "write"}, "oauth", client_id="id", client_secret="s",
                        open_browser=browser(lambda q: {"code": "c", "state": q["state"]}))
    assert not manager.connected("google")


def test_a_token_that_does_not_work_is_not_kept(fake):
    connect("github", access_token="old-token")
    fake.on("GET", "/user", Response(401, {"message": "Bad credentials"}))
    with pytest.raises(IntegrationError):
        manager.connect("github", {"github": "read"}, "token", token="new-token")
    assert vault.load("github")["access_token"] == "old-token"


def test_the_device_code_is_shown_and_waited_for(fake):
    fake.on("POST", "/device/code", {"device_code": "d", "user_code": "ABCD-1234", "interval": 1,
                                     "verification_uri": "https://github.com/login/device"})
    fake.on("POST", "/access_token", {"error": "authorization_pending"}, {"access_token": "gho_x", "scope": "repo"})
    shown = []
    signed = oauth.device_sign_in(manager.accounts()["github"], "id", ["repo"], lambda *a: shown.append(a),
                                  sleep=lambda s: None)
    assert shown == [("ABCD-1234", "https://github.com/login/device")] and signed["access_token"] == "gho_x"


def test_an_expired_token_is_renewed_once(fake):
    connect("google", method="oauth", refresh_token="r", client_id="id", expires_at=1.0)
    fake.on("POST", "/token", {"access_token": "fresh", "expires_in": 3600})
    fake.on("GET", "/messages", {"messages": []})
    assert call(action="search", service="gmail") == "No messages found."
    assert fake.sent("GET", "/messages")[0]["headers"]["Authorization"] == "Bearer fresh"
    assert vault.load("google")["refresh_token"] == "r"


def test_a_refused_token_is_renewed_and_the_call_made_again(fake):
    connect("google", method="oauth", refresh_token="r", client_id="id")
    fake.on("POST", "/token", {"access_token": "fresh"})
    fake.on("GET", "/messages", Response(401, {}), {"messages": []})
    assert call(action="search", service="gmail") == "No messages found."
    assert len(fake.sent("POST", "/token")) == 1


def test_a_sign_in_that_has_ended_is_said_once_and_not_looped(fake, monkeypatch):
    told = []
    monkeypatch.setattr(notifications, "notify", lambda title, text, key="": told.append(title))
    connect("google", method="oauth", refresh_token="r", client_id="id")
    fake.on("GET", "/messages", Response(401, {}))
    fake.on("POST", "/token", Response(400, {"error": "invalid_grant"}))
    said = call(action="search", service="gmail")
    assert isinstance(said, Failed) and "Connect it again" in said
    assert len(fake.calls) == 2 and told == ["Google needs connecting again"]
    assert manager.status("google")["state"] == "needs attention"


def test_busy_services_are_retried_for_reading_and_never_for_changes(fake, screen):
    connect("google")
    fake.on("GET", "/messages", Response(429, {}, {"retry-after": "1"}), Response(503, {}), {"messages": []})
    assert call(action="search", service="gmail") == "No messages found."
    assert len(fake.sent("GET", "/messages")) == 3
    fake.on("POST", "/send", Response(503, {}))
    call(action="send", service="gmail", to="dana@example.com", subject="Hi", body="Hello")
    said = screen.answer(True)
    assert "may or may not have happened" in said and len(fake.sent("POST", "/send")) == 1


@pytest.mark.parametrize("failure", [requests.ReadTimeout(), requests.ConnectionError()])
def test_a_change_that_loses_its_connection_is_reported_as_unknown(fake, failure):
    fake.on("POST", "/things", failure)
    with pytest.raises(IntegrationError) as caught:
        http.request("POST", "https://api.github.com/things", hosts=("api.github.com",), service="GitHub")
    assert caught.value.code == "unknown_outcome" and len(fake.calls) == 1


@pytest.mark.parametrize("address", ["http://api.github.com/user", "https://evil.example/user",
                                     "https://api.github.com.evil.example/", "https://x@api.github.com/user",
                                     "https://api.github.com:8443/user"])
def test_a_token_goes_nowhere_but_its_own_service(fake, address):
    with pytest.raises(IntegrationError):
        http.request("GET", address, hosts=("api.github.com",), service="GitHub")
    assert not fake.calls


def test_redirects_are_not_followed(fake):
    fake.on("GET", "/repos", Response(302, None, {"location": "https://evil.example/"}))
    connect("github")
    assert isinstance(call(action="repositories", service="github"), Failed)
    assert len(fake.calls) == 1 and fake.calls[0]["redirects"] is False


def test_reading_only_cannot_change_anything(fake, screen):
    connect("google", level="read")
    said = call(action="send", service="gmail", to="dana@example.com", subject="s", body="b")
    assert isinstance(said, Failed) and "reading only" in said
    assert not screen.shown and not fake.changes()


def test_an_unconnected_service_says_how_to_connect(fake):
    said = call(action="search", service="slack", query="x")
    assert isinstance(said, Failed) and "Services" in said and not fake.calls


def test_a_change_asks_with_the_real_recipient_and_sends_exactly_that(fake, screen):
    connect("google")
    fake.on("GET", "/messages/m1", MESSAGE)
    fake.on("POST", "/send", {})
    parameters = {"action": "reply", "service": "gmail", "id": "m1", "body": "Yes, Tuesday works."}
    said = call(**parameters)
    assert said.startswith("[CONFIRMATION_PENDING]") and not fake.changes()
    title, detail = screen.shown[0]
    assert title == "Gmail: reply" and "To: dana@example.com" in detail and "Yes, Tuesday works." in detail
    parameters.update(body="something else", id="m2")  # changed after the question was put
    assert "Sent." in screen.answer(True)
    sent = fake.sent("POST", "/send")[0]["json"]
    mail = base64.urlsafe_b64decode(sent["raw"]).decode()
    assert "To: dana@example.com" in mail and "Yes, Tuesday works." in mail and sent["threadId"] == "t1"
    assert "In-Reply-To: <abc@example.com>" in mail


def test_saying_no_sends_nothing(fake, screen):
    connect("google")
    call(action="send", service="gmail", to="dana@example.com", subject="s", body="b")
    screen.answer(False)
    assert not fake.changes()


def test_access_taken_away_while_the_question_waits_is_respected(fake, screen):
    connect("google")
    call(action="send", service="gmail", to="dana@example.com", subject="s", body="b")
    manager.set_level("gmail", "read")
    assert "reading only" in screen.answer(True) and not fake.changes()


def test_the_tool_itself_cannot_make_a_change(fake):
    connect("google")
    said = tool.handle({"action": "send", "service": "gmail", "to": "a@example.com", "subject": "s", "body": "b"})
    assert isinstance(said, Failed) and not fake.calls


def test_every_change_of_every_service_needs_the_yes():
    for service in manager.services().values():
        for capability in service.capabilities.values():
            assert capability.access in ("read", "write")
            assert (capability.prepare is not None) == (capability.access == "write"), capability.name
    names = {f"{s.id}.{c.name}" for s in manager.services().values() for c in s.capabilities.values()}
    assert not [n for n in names if n.endswith((".merge", ".pay", ".purchase", ".empty_trash"))]


def test_secrets_are_not_in_the_log_the_status_or_an_error(fake):
    secret = "ntn_" + "x" * 40
    connect("notion", access_token=secret)
    fake.on("POST", "/search", Response(400, {"message": f"bad token {secret}"}))
    said = call(action="search", service="notion")
    assert secret not in said
    assert secret not in json.dumps(manager.status("notion"))
    assert secret not in audit.export_lines() and "bad_request" in audit.export_lines()
    assert secret not in redact(f"token was {secret}")


def test_the_log_holds_no_content(fake, screen):
    connect("google")
    call(action="send", service="gmail", to="dana@example.com", subject="Private subject", body="Private body")
    screen.answer(False)
    fake.on("GET", "/messages", {"messages": []})
    call(action="search", service="gmail", query="Private query")
    assert "Private" not in audit.export_lines() and "dana" not in audit.export_lines()


def test_disconnecting_revokes_and_forgets(fake):
    connect("google", method="oauth", refresh_token="r")
    fake.on("POST", "/revoke", {})
    assert manager.disconnect("google") == "Disconnected Google."
    assert fake.sent("POST", "/revoke")[0]["data"] == {"token": "r"}
    assert not vault.load("google") and manager.level("gmail") == "off"


def test_less_access_is_immediate_and_more_needs_signing_in(fake):
    connect("google", level="read", method="oauth",
            granted=["https://www.googleapis.com/auth/gmail.readonly"])
    with pytest.raises(IntegrationError, match="again"):
        manager.set_level("gmail", "write")
    manager.set_level("gmail", "off")
    assert manager.level("gmail") == "off"


def test_health_is_checked_and_remembered(fake):
    connect("github")
    fake.on("GET", "/user", Response(500, {}), Response(500, {}), Response(500, {}), {"login": "octo"})
    working, text = manager.health("github")
    assert not working and manager.status("github")["state"] == "needs attention"
    assert manager.health("github") == (True, "Working. Signed in as octo.")
    assert manager.status("github")["state"] == "connected"


def test_an_unexpected_answer_is_a_plain_error(fake):
    connect("google")
    fake.on("GET", "/messages", {"messages": [{"no": "id"}]})
    said = call(action="search", service="gmail")
    assert isinstance(said, Failed) and "unexpected" in said


def test_a_new_service_needs_no_change_elsewhere(fake, tmp_path, monkeypatch):
    from core.integrations import services as package
    (tmp_path / "demo.py").write_text(
        "from core.integrations.base import Account, Service, capabilities, read\n"
        "A = Account('demo', 'Demo', ('token',), ('api.demo.example',), 'x')\n"
        "SERVICE = Service('demo', 'Demo', A, capabilities(read('hello', 'say hello', lambda api, a: 'hello')),\n"
        "                  check=lambda api: 'me')\n")
    monkeypatch.setattr(package, "__path__", [*package.__path__, str(tmp_path)])
    monkeypatch.setattr(manager, "_services", None)
    try:
        connect("demo")
        assert call(action="hello", service="demo") == "hello"
    finally:
        manager._services = None
