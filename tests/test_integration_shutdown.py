"""Shutting down by voice closes the app the ordinary way, so nothing is cut off."""
import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock


def test_voice_shutdown_quits_through_the_window(monkeypatch):
    import main
    monkeypatch.setattr(os, "_exit", lambda code: (_ for _ in ()).throw(AssertionError("process was killed")))
    real_sleep = asyncio.sleep
    monkeypatch.setattr(main.asyncio, "sleep", lambda seconds, *a: real_sleep(0))
    runtime = main.AssistantWorkerLive.__new__(main.AssistantWorkerLive)
    runtime.ui, runtime.session = Mock(), None
    runtime._save_session_summary = AsyncMock()

    async def go():
        await runtime._execute_tool_impl(SimpleNamespace(id="1", name="shutdown_assistant", args={}))
        for _ in range(10):
            await real_sleep(0)

    runtime._action_registry = runtime._plugin_registry = Mock(scheduling=Mock(return_value=None))
    asyncio.run(go())
    runtime.ui.quit_app.assert_called_once_with()


def test_the_window_quits_from_any_thread():
    import ui
    face = ui.AssistantWorkerUI.__new__(ui.AssistantWorkerUI)
    face._win = Mock()
    face.quit_app()
    face._win._quit_sig.emit.assert_called_once_with()
