"""A stand-in for the network: it answers like the services and records what was asked."""
import json
import threading

import requests

from core import confirm
from core.integrations import http, manager, vault


class Response:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self.headers = status, headers or {}
        self.content = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()

    def iter_content(self, size):
        yield self.content

    def json(self):
        return json.loads(self.content)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Fake:
    def __init__(self):
        self.calls, self.routes = [], []

    def on(self, method, ending, *answers):
        """Answer requests whose address ends with `ending`; several answers are given in turn."""
        self.routes.insert(0, (method, ending, list(answers)))
        return self

    def __call__(self, method, url, headers=None, params=None, json=None, data=None, **options):
        self.calls.append({"method": method, "url": url, "headers": headers or {}, "params": params,
                           "json": json, "data": data, "redirects": options.get("allow_redirects")})
        matching = [(ending, answers) for wanted, ending, answers in self.routes
                    if wanted == method and url.endswith(ending)]
        if not matching:
            return Response(404, {"error": {"message": f"no stand-in for {method} {url}"}})
        answers = max(matching, key=lambda found: len(found[0]))[1]  # the most exact one, the newest of equals
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, Response) else Response(200, answer)

    def sent(self, method, ending):
        return [c for c in self.calls if c["method"] == method and c["url"].endswith(ending)]

    def changes(self):
        return [c for c in self.calls if c["method"] != "GET" and not c["url"].endswith("/search")]


def install(monkeypatch) -> Fake:
    fake = Fake()
    monkeypatch.setattr(requests, "request", fake)
    monkeypatch.setattr(http, "_sleep", lambda seconds: None)
    return fake


def connect(account, level="write", **fields):
    """As if the user had connected every service of the account at this level."""
    levels = {service.id: level for service in manager.of_account(account)}
    vault.update(account, **{"method": "token", "access_token": "test-access-token", "levels": levels, **fields})


class Screen:
    """The on-screen question, without a window."""

    def __init__(self):
        self.shown = []
        self.before = (confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending)
        confirm.bind(lambda title, detail: self.shown.append((title, detail)), lambda: None)
        confirm._pending = None

    def answer(self, allow: bool) -> str:
        done, outcome = threading.Event(), []
        confirm.follow(lambda result: (outcome.append(result), done.set()), done.set)
        confirm.resolve(allow)
        assert done.wait(10)
        return outcome[0] if outcome else ""

    def restore(self):
        confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending = self.before
