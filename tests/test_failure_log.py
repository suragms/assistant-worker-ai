"""The installed app has no console, so failures have to reach its log file."""
import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("sounddevice")
from main import AssistantWorkerLive  # noqa: E402


def test_a_failed_tool_is_logged_without_what_it_was_working_on(caplog):
    app = object.__new__(AssistantWorkerLive)
    app.ui, app.speak = Mock(), Mock()
    app._plugin_registry = Mock(**{"scheduling.return_value": None})
    app._action_registry = Mock(**{"has.return_value": True, "scheduling.return_value": None})
    app._action_registry.run.side_effect = ValueError("cannot open private-name.txt")
    call = SimpleNamespace(id="1", name="file_controller", args={"action": "read"})
    with caplog.at_level(logging.WARNING, logger="assistant"):
        asyncio.run(app._execute_tool_impl(call))
    assert "file_controller" in caplog.text and "ValueError" in caplog.text
    assert "private-name" not in caplog.text
