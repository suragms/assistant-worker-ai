"""What reaches the log file, the only record the installed app keeps: failures, the tools the AI
asked for and the answers to questions on screen. Names only, never what they were about."""
import asyncio
import logging
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import confirm


def run_tool(caplog, args, error=None):
    pytest.importorskip("sounddevice")
    from main import AssistantWorkerLive
    app = object.__new__(AssistantWorkerLive)
    app.ui, app.speak = Mock(), Mock()
    app._plugin_registry = Mock(**{"scheduling.return_value": None})
    app._action_registry = Mock(**{"has.return_value": True, "scheduling.return_value": None,
                                   "run.return_value": "private-name.txt says hello"})
    app._action_registry.run.side_effect = error
    call = SimpleNamespace(id="1", name="file_controller", args=args)
    with caplog.at_level(logging.INFO, logger="assistant"):
        asyncio.run(app._execute_tool_impl(call))
    return caplog.text


def test_a_failed_tool_is_logged_without_what_it_was_working_on(caplog):
    log = run_tool(caplog, {"action": "read"}, ValueError("cannot open private-name.txt"))
    assert "Tool file_controller failed (ValueError)" in log and "private-name" not in log


def test_each_tool_the_ai_asks_for_is_recorded_by_name_only(caplog):
    log = run_tool(caplog, {"action": "read", "path": "private-name.txt"})
    assert "tool: file_controller read" in log and "private-name" not in log


def test_an_operation_that_is_not_a_name_is_left_out(caplog):
    log = run_tool(caplog, {"action": "open the diary\nof private-name"})
    assert "tool: file_controller" in log and "diary" not in log


def test_each_question_and_its_answer_are_recorded_without_the_details(caplog, monkeypatch):
    finished = threading.Event()
    for name, value in (("_show_cb", lambda title, detail: None), ("_hide_cb", None), ("_log_cb", None),
                        ("_done_cb", lambda title, result: finished.set()), ("_pending", None)):
        monkeypatch.setattr(confirm, name, value)

    def ask():
        confirm.request("delete", "Files: delete", "private-name.txt", lambda: "removed private-name.txt")

    with caplog.at_level(logging.INFO, logger="assistant.audit"):
        ask()
        confirm.resolve(False)
        ask()
        confirm.resolve(True)
        assert finished.wait(5)
    lines = [record.getMessage() for record in caplog.records if record.name == "assistant.audit"]
    assert lines == ["asked: Files: delete", "cancelled: Files: delete",
                     "asked: Files: delete", "allowed: Files: delete"]
