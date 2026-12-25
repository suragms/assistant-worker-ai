"""What the first start and the settings save has to reach every part that uses it."""
import asyncio
import json
import socket

import pytest


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """A settings file of its own, as every part of the app sees it."""
    import memory.config_manager as config
    path = tmp_path / "config" / "api_keys.json"
    path.parent.mkdir()
    monkeypatch.setattr(config, "CONFIG_FILE", path)
    monkeypatch.setattr(config, "CONFIG_DIR", path.parent)
    return path


def test_every_feature_uses_the_key_from_the_setup_and_a_new_one_at_once(settings):
    from actions import computer_control
    from core import gemini
    settings.write_text(json.dumps({"gemini_api_key": "first"}))
    assert (gemini.api_key(), computer_control._get_api_key()) == ("first", "first")
    settings.write_text(json.dumps({"gemini_api_key": "second"}))
    assert (gemini.api_key(), computer_control._get_api_key()) == ("second", "second")
    settings.unlink()
    assert gemini.api_key() == ""


def test_the_found_camera_is_saved_with_the_other_settings(settings):
    from actions import screen_processor
    settings.write_text(json.dumps({"gemini_api_key": "kept"}))
    screen_processor._save_config_key("camera_index", 2)
    assert json.loads(settings.read_text()) == {"gemini_api_key": "kept", "camera_index": 2}
    settings.write_text("not finished {")  # someone else is writing it at this moment
    screen_processor._save_config_key("camera_index", 1)
    assert settings.read_text() == "not finished {"


def test_the_phone_page_is_found_in_the_installed_app(monkeypatch, tmp_path):
    """There the files lie in the bundle, not next to the program."""
    import subprocess
    import sys
    code = ("import sys, pathlib; sys.frozen = True; sys._MEIPASS = str(pathlib.Path.cwd()); "
            f"sys.executable = {str(tmp_path / 'AssistantWorker.exe')!r}\n"
            "import dashboard.server as server; assert '<' in server._read('app.html')")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-600:]


@pytest.fixture
def phone(monkeypatch, tmp_path):
    server = pytest.importorskip("dashboard.server")
    if not server._DEPS_OK:
        pytest.skip("fastapi and uvicorn are optional")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        monkeypatch.setattr(server, "PORT", probe.getsockname()[1])
    monkeypatch.setattr(server, "CERTS_DIR", tmp_path / "certs")
    monkeypatch.setattr(server, "_ensure_network_access", lambda port: None)
    return server


class Assistant:
    """As much of the assistant as control from the phone needs."""

    def __init__(self):
        from unittest.mock import Mock
        self.ui, self._dashboard, self._dashboard_tasks, self._asst_name = Mock(), None, [], "Robin"
        self._on_phone_connected = self._agent_control_command = self._tell_phones = lambda *_: None

    async def _process_dashboard_commands(self):
        await asyncio.sleep(60)
    _relay_phone_audio = _process_dashboard_commands

    async def start(self):
        import main
        await main.AssistantWorkerLive._start_dashboard(self)
        for task in self._dashboard_tasks:
            task.cancel()


def test_the_code_for_the_phone_comes_up_when_the_phone_can_really_connect(phone):
    assistant, seen = Assistant(), []

    def ready(_show):
        with socket.create_connection(("127.0.0.1", phone.PORT), timeout=2):
            seen.append(assistant._dashboard.get_url())
    assistant.ui.phone_control_ready.side_effect = ready
    asyncio.run(assistant.start())
    assert seen and seen[0].startswith("https://"), "the address has to be the one that is served"


def test_a_taken_port_is_reported_and_leaves_the_assistant_running(phone):
    assistant = Assistant()

    async def run():
        await assistant.start()
        return "still running"
    with socket.socket() as taken:
        taken.bind(("0.0.0.0", phone.PORT))
        taken.listen()
        assert asyncio.run(run()) == "still running"
    assistant.ui.phone_control_ready.assert_not_called()
    assert "port" in assistant.ui.write_log.call_args.args[0]
    assert assistant._dashboard is None, "the next press tries again"


def test_a_new_microphone_is_used_at_once_by_the_offline_voice_too(monkeypatch):
    pytest.importorskip("sounddevice")
    import threading
    import time
    from unittest.mock import AsyncMock, Mock
    import main
    monkeypatch.setattr(main, "get_voice_mode", lambda: "offline")
    monkeypatch.setattr(main, "uses_other_provider", lambda: False)
    for name in ("confirm_gate", "audio_devices", "set_trim_notifier"):
        monkeypatch.setattr(main, name, Mock())
    assistant = Mock(_stopped=threading.Event(), _wake_enabled=False, _briefing_done=True, _session_log=[])
    assistant._stop_offline_voice = AsyncMock()
    starts = []

    def started():
        starts.append(time.monotonic())
        if len(starts) == 1:  # what the panel "Microphone and speakers" asks for when it is saved
            asyncio.get_running_loop().call_later(
                .02, lambda: main.AssistantWorkerLive.request_reconnect(assistant, reason="audio device"))
        else:
            assistant._stopped.set()
    assistant._offline_voice.start.side_effect = started
    asyncio.run(asyncio.wait_for(main.AssistantWorkerLive._run(assistant), 5))
    assert len(starts) == 2 and starts[1] - starts[0] < .8
    assistant._stop_offline_voice.assert_awaited()
