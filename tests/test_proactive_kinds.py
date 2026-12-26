"""Each kind of notification can be turned off, and the app says when it is unwell."""
from collections import namedtuple
from datetime import datetime

import pytest

from core import diagnostics, notifications
from core.workflows import scheduler

NOON = datetime(2026, 5, 4, 12, 0)


@pytest.mark.parametrize("key, kind", [("event:1", "meetings"), ("tasks:d", "deadlines"), ("mail:9", "mail"),
                                       ("workflow:a", "failures"), ("unfinished:x", "failures"),
                                       ("habit:y", "suggestions"), ("health:disk", "health")])
def test_a_muted_kind_stays_silent_and_the_others_do_not(key, kind):
    notifications.configure(kind=kind, on=False)
    assert notifications.notify("t", "x", key=key, now=NOON) == "off"
    assert notifications.notify("t", "other", key="expired:github", now=NOON) == "delivered"
    notifications.configure(kind=kind, on=True)
    assert notifications.notify("t", "x", key=key, now=NOON) == "delivered"


def test_an_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        notifications.configure(kind="weather", on=False)


def test_low_disk_and_an_unclean_end_are_said(monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr("shutil.disk_usage", lambda path: usage(10, 9, 200 * 2**20))
    monkeypatch.setattr(diagnostics, "last_session_unclean", True)
    said = []
    notifications.bind(lambda title, text: said.append(title))
    try:
        scheduler.health(NOON)
        scheduler.health(NOON)
    finally:
        notifications.bind(None)
    assert said == ["Low disk space", "The app did not close properly"], "each is said once"


def test_a_healthy_pc_says_nothing(monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr("shutil.disk_usage", lambda path: usage(10, 1, 50 * 2**30))
    monkeypatch.setattr(diagnostics, "last_session_unclean", False)
    scheduler.health(NOON)
    assert notifications.history() == []
