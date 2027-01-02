"""Resource/lifecycle regressions use real scheduling and synthetic providers.

These are not physical 4 GB, microphone-accuracy or live-cloud acceptance tests.
"""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import threading
import types
from unittest.mock import Mock

import pytest

from core.resource_governor import ResourceGovernor, ResourcePressure, PerformanceMode, hardware_mode

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("ram,cpus,expected", [(3840, 4, "ECO"), (4096, 2, "ECO"),
    (8192, 8, "BALANCED"), (15952, 8, "PERFORMANCE"), (32768, 2, "ECO")])
def test_physical_hardware_tier(ram, cpus, expected):
    assert hardware_mode(ram, cpus).value == expected


def sample(gov, ram, cpu=0, battery=False):
    return gov.update_metrics(force=True, ram_override_mb=ram, cpu_override_percent=cpu, battery_override=battery)


def test_four_gb_tier_survives_pressure_recovery():
    gov = ResourceGovernor(total_ram_mb=4096, logical_cpus=2)
    for ram, pressure in [(300, ResourcePressure.CRITICAL), (600, ResourcePressure.CRITICAL),
                           (800, ResourcePressure.CONSTRAINED), (1800, ResourcePressure.NORMAL)]:
        sample(gov, ram)
        policy = gov.get_effective_policy()
        assert gov.hardware_tier == PerformanceMode.ECO
        assert policy.effective_mode == PerformanceMode.ECO
        assert policy.pressure == pressure
        assert not policy.allow_browser_prewarm and not policy.allow_model_preload
        assert policy.max_expensive_operations == 1


def test_cpu_hysteresis_and_battery_recovery():
    gov = ResourceGovernor(total_ram_mb=16384, logical_cpus=8)
    sample(gov, 10000)
    for _ in range(2):
        sample(gov, 10000, cpu=95)
        assert gov.get_effective_policy().effective_mode == PerformanceMode.PERFORMANCE
    sample(gov, 10000, cpu=95)
    assert gov.get_effective_policy().effective_mode == PerformanceMode.ECO
    for _ in range(3):
        sample(gov, 10000, cpu=30)
    assert gov.get_effective_policy().effective_mode == PerformanceMode.PERFORMANCE
    sample(gov, 10000, battery=True)
    assert gov.get_effective_policy().effective_mode == PerformanceMode.ECO
    sample(gov, 10000)
    assert gov.get_effective_policy().effective_mode == PerformanceMode.PERFORMANCE


def test_governor_worker_idempotent_and_stops():
    gov = ResourceGovernor()
    gov.start_monitoring()
    worker = gov._thread
    gov.start_monitoring()
    assert gov._thread is worker
    gov.stop_monitoring()
    assert not worker.is_alive()


def test_policy_reads_do_not_probe_os(monkeypatch):
    gov = ResourceGovernor()
    monkeypatch.setattr(gov, "get_available_ram_mb", Mock(side_effect=AssertionError("GUI probe")))
    gov.get_effective_policy()
    gov.get_pressure()


def test_literal_action_discovery_never_executes_until_run(tmp_path, monkeypatch):
    from core.action_loader import discover_actions
    # This test is about loading. The permission gate, which asks before a tool it
    # does not know, has its own tests in test_action_policy.py.
    monkeypatch.setattr("core.legacy_policy.guarded_call", lambda name, parameters, run: run())
    path = tmp_path / "lightweight_fixture.py"
    path.write_text("raise RuntimeError('on demand only')\n"
                    "def act(parameters): return 'ok'\n"
                    "TOOL={'name':'fixture','description':'Example','handler':act}\n")
    registry = discover_actions(tmp_path, lazy=True, logger=lambda text: None)
    assert registry.has("fixture")
    assert "actions.lightweight_fixture" not in sys.modules
    assert "on demand only" in registry.run("fixture", {})
    assert "actions.lightweight_fixture" not in sys.modules


def test_lazy_plugin_metadata_settings_and_invocation(tmp_path):
    from core.plugin_loader import discover_plugins
    path = tmp_path / "lightweight_fixture.py"
    path.write_text("PLUGIN={'name':'fixture','description':'Example'}\n"
                    "PLUGIN_SETTINGS={'fields':[]}\n"
                    "def run(parameters): return parameters['answer']\n")
    registry = discover_plugins(tmp_path, set(), lazy=True, logger=lambda text: None)
    assert registry.has("fixture")
    assert "plugins.lightweight_fixture" not in sys.modules
    assert registry.run("fixture", {"answer": "working"}) == "working"
    sys.modules.pop("plugins.lightweight_fixture", None)


def test_source_startup_does_not_import_optional_engines():
    code = """
import sys
import main
from core.paths import FACE_MODEL_PATH
ui = main.AssistantWorkerUI(str(FACE_MODEL_PATH))
runtime = main.AssistantWorkerLive(ui)
heavy = [m for m in ('cv2', 'playwright.async_api', 'torch', 'vosk', 'faster_whisper',
                    'pyttsx3', 'fastapi', 'google.genai', 'PyQt6.QtMultimediaWidgets') if m in sys.modules]
assert not heavy, heavy
assert len(runtime._action_registry.names()) == 34
runtime.stop()
ui._win._agent_controls.shutdown()
ui._win._tray.hide()
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=40)
    assert result.returncode == 0, result.stdout + result.stderr


def test_browser_thread_stops_and_init_errors_propagate(monkeypatch):
    from actions.browser_control import _BrowserSession
    monkeypatch.setattr("actions.browser_control._resolve_browser", lambda name: {})
    async def initialize(self):
        self._pw = None
    monkeypatch.setattr(_BrowserSession, "_async_init", initialize)
    session = _BrowserSession("fixture")
    session.start()
    assert session._thread.is_alive()
    session.close()
    assert not session._thread.is_alive()
    assert session._loop.is_closed()
    async def fail(self):
        raise ImportError("fixture missing provider")
    monkeypatch.setattr(_BrowserSession, "_async_init", fail)
    failed = _BrowserSession("fixture")
    with pytest.raises(RuntimeError, match="missing provider"):
        failed.start()
    assert not failed._thread.is_alive()


def test_screenshots_are_returned_but_not_cached():
    from core.screen_context import ScreenContext, ScreenContextEngine, ScreenScope
    provider = Mock()
    provider.observe.return_value = ScreenContext(screenshot=b"private pixels")
    screen = ScreenContextEngine(provider)
    screen.set_scope(ScreenScope.WINDOW)
    assert screen.observe(screenshot=True).screenshot == b"private pixels"
    assert screen._cache.screenshot is None
    assert screen.observe().screenshot is None


def test_deleted_voice_widgets_unregister_listeners():
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QCoreApplication, QEvent
    from core.resource_governor import get_resource_governor
    from widgets.voice_orb import VoiceOrbWidget
    app = QApplication.instance() or QApplication([])
    gov = get_resource_governor()
    count = len(gov._listeners)
    for _ in range(20):
        orb = VoiceOrbWidget()
        orb.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert len(gov._listeners) == count


def test_offline_callback_is_bounded_and_respects_mute():
    from core.offline_voice import OfflineVoiceService
    service = OfflineVoiceService(Mock(), Mock(), Mock(), lambda: True)
    for _ in range(1000):
        service._callback(b"pcm", 0, None, None)
    assert service.audio.qsize() == 32
    service._clear_audio()
    service.can_listen = lambda: False
    service._callback(b"pcm", 0, None, None)
    assert service.audio.empty()


def test_local_tts_not_constructed_at_startup(monkeypatch):
    from core.offline_fallback import OfflineFallbackManager
    initialize = Mock(side_effect=AssertionError("eager local TTS"))
    monkeypatch.setattr(OfflineFallbackManager, "_init_tts", initialize)
    OfflineFallbackManager()
    initialize.assert_not_called()


def test_microphone_backpressure_keeps_current_audio():
    from main import AssistantWorkerLive
    runtime = AssistantWorkerLive.__new__(AssistantWorkerLive)
    runtime.out_queue = asyncio.Queue(maxsize=2)
    runtime._stopped = threading.Event()
    for data in (b"old", b"recent", b"now"):
        runtime._enqueue_microphone(data)
    assert runtime.out_queue.qsize() == 2
    assert runtime.out_queue.get_nowait() == b"recent"
    assert runtime.out_queue.get_nowait() == b"now"


@pytest.mark.asyncio
async def test_runtime_shutdown_cancels_session_without_reconnect(monkeypatch):
    import main
    from unittest.mock import AsyncMock
    ui = Mock()
    ui.muted = False
    monkeypatch.setattr(main, "get_push_to_talk_enabled", lambda: False)
    monkeypatch.setattr(main, "get_wake_word_enabled", lambda: False)
    monkeypatch.setattr(main, "get_brief_enabled", lambda: False)  # the briefing would fetch the news
    monkeypatch.setattr(main, "get_voice_mode", lambda: "cloud")
    monkeypatch.setattr(main, "_get_api_key", lambda: "fixture")
    monkeypatch.setattr(main.audio_devices, "prefetch", lambda: None)
    monkeypatch.setattr(main._gemini, "live_model", lambda: "fixture")
    runtime = main.AssistantWorkerLive(ui)
    runtime._build_config = lambda: {}
    async def wait():
        await asyncio.Event().wait()
    for name in ("_listen_audio", "_play_audio", "_receive_audio"):
        monkeypatch.setattr(runtime, name, wait)
    session = Mock()
    session.close = AsyncMock()
    class Connection:
        async def __aenter__(self):
            return session
        async def __aexit__(self, *args):
            pass
    client = Mock()
    client.aio.live.connect.return_value = Connection()
    client.aio.aclose = AsyncMock()
    monkeypatch.setattr(main, "get_genai", lambda: types.SimpleNamespace(Client=lambda **kwargs: client))
    task = asyncio.create_task(runtime.run())
    for _ in range(30):
        if runtime.session:
            break
        await asyncio.sleep(.01)
    assert runtime.session is session
    runtime.stop()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 3)
    client.aio.aclose.assert_awaited_once()
    assert runtime.session is None
    assert client.aio.live.connect.call_count == 1


@pytest.mark.asyncio
async def test_runtime_network_failure_enters_offline_and_stops(monkeypatch):
    import main
    from unittest.mock import AsyncMock
    monkeypatch.setattr(main, "get_push_to_talk_enabled", lambda: False)
    monkeypatch.setattr(main, "get_wake_word_enabled", lambda: False)
    monkeypatch.setattr(main, "get_voice_mode", lambda: "automatic")
    monkeypatch.setattr(main, "_get_api_key", lambda: "fixture")
    monkeypatch.setattr(main.audio_devices, "prefetch", lambda: None)
    monkeypatch.setattr(main._gemini, "live_model", lambda: "fixture")
    monkeypatch.setattr(main._gemini, "note_live_failure", lambda *args: False)
    runtime = main.AssistantWorkerLive(Mock())
    runtime._build_config = lambda: {}
    runtime._briefing_done = True
    runtime._offline_voice.start = Mock()
    runtime._offline_mgr.check_connectivity = lambda: False
    class Connection:
        async def __aenter__(self):
            raise OSError("fixture socket unavailable")
        async def __aexit__(self, *args):
            pass
    client = Mock()
    client.aio.live.connect.return_value = Connection()
    client.aio.aclose = AsyncMock()
    monkeypatch.setattr(main, "get_genai", lambda: types.SimpleNamespace(Client=lambda **kwargs: client))
    task = asyncio.create_task(runtime.run())
    for _ in range(40):
        if runtime._offline_active:
            break
        await asyncio.sleep(.01)
    assert runtime._offline_active
    runtime._offline_voice.start.assert_called_once()
    runtime.stop()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 3)
    client.aio.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_expensive_tool_admission_reserves_audio_workers(monkeypatch):
    from main import AssistantWorkerLive
    import core.resource_governor
    fake = types.SimpleNamespace(get_effective_policy=lambda: types.SimpleNamespace(max_expensive_operations=1))
    monkeypatch.setattr(core.resource_governor, "get_resource_governor", lambda: fake)
    runtime = AssistantWorkerLive.__new__(AssistantWorkerLive)
    entered = []
    release = asyncio.Event()
    async def implement(call):
        entered.append(call)
        await release.wait()
    runtime._execute_tool_impl = implement
    first = asyncio.create_task(runtime._execute_tool("first"))
    second = asyncio.create_task(runtime._execute_tool("second"))
    await asyncio.sleep(.03)
    assert entered == ["first"]
    release.set()
    await asyncio.gather(first, second)
    assert entered == ["first", "second"]
    assert runtime._active_expensive == 0


def test_optional_tts_constructor_does_not_load_model(monkeypatch):
    from core.tts import KokoroTTSEngine, TTSPlayer
    monkeypatch.setattr(KokoroTTSEngine, "_init", Mock(side_effect=AssertionError("preload")))
    engine = KokoroTTSEngine()
    assert engine._pipeline is None
    player = TTSPlayer(engine)
    engine._pipeline = object()
    assert player.release_idle()
    assert engine._pipeline is None


def test_echo_cache_preserves_exact_spectral_results():
    import numpy as np
    from core.echo import band_energies, _spectral_layout, _BAND_EDGES
    pcm = (np.sin(np.arange(1024) * .3) * 10000).astype(np.int16)
    values = np.asarray(pcm, dtype=np.float32)
    values = values - values.mean()
    magnitude = np.abs(np.fft.rfft(values * np.hanning(values.size), n=1024))
    frequencies = np.fft.rfftfreq(1024, 1/16000)
    expected = np.array([magnitude[(frequencies >= lo) & (frequencies < hi)].sum()
                         for lo, hi in zip(_BAND_EDGES, _BAND_EDGES[1:])], dtype=np.float32)
    np.testing.assert_array_equal(band_energies(pcm, 16000), expected)
    for size in range(64, 84):
        _spectral_layout(size, 16000)
    assert _spectral_layout.cache_info().currsize <= 8


def test_device_picker_cache_miss_does_not_probe_on_gui_thread(monkeypatch):
    from core import audio_devices
    monkeypatch.setattr(audio_devices, "_cache", None)
    monkeypatch.setattr(audio_devices, "prefetch", Mock())
    monkeypatch.setattr(audio_devices, "_query", Mock(side_effect=AssertionError("GUI enumeration")))
    assert audio_devices.list_devices("input", nonblocking=True) == []
    audio_devices.prefetch.assert_called_once()


def test_local_speech_is_reported_while_it_sounds():
    from core.offline_voice import OfflineVoiceService
    heard = []
    manager = Mock()
    manager.speak.side_effect = lambda *args: heard.append("sound")
    service = OfflineVoiceService(manager, Mock(), Mock(), lambda: True, on_speaking=heard.append)
    service._speak("Hello.", 100)
    assert heard == [True, "sound", False]


def test_offline_worker_releases_model_and_microphone(tmp_path, monkeypatch):
    import core.stt
    import core.paths
    import sounddevice
    import memory.config_manager
    from core.offline_voice import OfflineVoiceService
    model = tmp_path / "vosk-model-small-en-us-0.15" / "am"
    model.mkdir(parents=True)
    (model / "final.mdl").write_bytes(b"fixture")
    monkeypatch.setattr(core.paths, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(memory.config_manager, "get_offline_stt_backend", lambda: "vosk")
    monkeypatch.setattr(memory.config_manager, "get_input_device", lambda: "")
    from core import audio_devices
    monkeypatch.setattr(audio_devices, "resolve", lambda *args: None)
    recognizer = Mock()
    recognizer.process_chunk.return_value = ("what time is it", True)
    monkeypatch.setattr(core.stt, "VoskSTT", lambda path: recognizer)
    manager = Mock()
    results = []
    service = OfflineVoiceService(manager, lambda text: (results.append(text), service.stop()), Mock(), lambda: True)
    stream = Mock()
    def create_stream(**kwargs):
        stream.start.side_effect = lambda: kwargs["callback"](bytes(2048), 1024, None, None)
        return stream
    monkeypatch.setattr(sounddevice, "RawInputStream", create_stream)
    service.start()
    assert service.join(3)
    assert results == ["what time is it"]
    stream.close.assert_called_once()
    recognizer.close.assert_called_once()
    manager.release_tts.assert_called_once()
    assert service.recognizer is None


@pytest.mark.parametrize("mode,device,threads", [(PerformanceMode.ECO, "cpu", 2),
                                               (PerformanceMode.PERFORMANCE, "cuda", 4)])
def test_whisper_uses_provider_gpu_probe_and_bounded_cpu(monkeypatch, mode, device, threads):
    import core.resource_governor
    import core.stt
    model = Mock()
    gpu_probe = Mock(return_value=1)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=model))
    monkeypatch.setitem(sys.modules, "ctranslate2", types.SimpleNamespace(get_cuda_device_count=gpu_probe))
    policy = types.SimpleNamespace(effective_mode=mode)
    monkeypatch.setattr(core.resource_governor, "get_resource_governor", lambda: types.SimpleNamespace(get_effective_policy=lambda: policy))
    recognizer = core.stt.WhisperSTT("tiny", local_files_only=True)
    assert model.call_args.kwargs["device"] == device
    assert model.call_args.kwargs["cpu_threads"] == threads
    assert model.call_args.kwargs["num_workers"] == 1
    assert model.call_args.kwargs["local_files_only"]
    if mode == PerformanceMode.ECO:
        gpu_probe.assert_not_called()
    recognizer.close()
    assert recognizer._model is None


def test_floating_controller_survives_minimize_and_releases_listeners():
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QCoreApplication, QEvent
    from core.resource_governor import get_resource_governor
    from core.agent_runtime import get_runtime
    from core.paths import FACE_MODEL_PATH
    from ui import AssistantWorkerUI
    app = QApplication.instance() or QApplication([])
    governor, runtime = get_resource_governor(), get_runtime()
    before = len(governor._listeners), len(runtime.listeners)
    ui = AssistantWorkerUI(str(FACE_MODEL_PATH))
    controls = ui._win._agent_controls
    controls.floating.reveal()
    ui._win.showMinimized()
    app.processEvents()
    assert controls.floating.isVisible()
    ui._win.showNormal()
    app.processEvents()
    controls.shutdown()
    ui._win._tray.hide()
    ui._win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert (len(governor._listeners), len(runtime.listeners)) == before


def test_windows_freed_by_the_garbage_collector_do_not_crash_python():
    code = """
import gc
from PyQt6.QtWidgets import QApplication
from core.agent_runtime import get_runtime
from core.paths import FACE_MODEL_PATH
from core.resource_governor import get_resource_governor
from ui import AssistantWorkerUI
app = QApplication([])
governor, runtime = get_resource_governor(), get_runtime()
before = len(governor._listeners), len(runtime.listeners)
def open_window():
    ui = AssistantWorkerUI(str(FACE_MODEL_PATH))
    ui._win._agent_controls.shutdown()
    assert (len(governor._listeners), len(runtime.listeners)) != before
for _ in range(3):
    open_window()
    gc.collect()
    app.processEvents()
gc.collect()
print("released" if (len(governor._listeners), len(runtime.listeners)) == before else "still listening")
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[-1] == "released"


def test_application_object_outlives_the_code_that_opened_the_window():
    # Releasing it frees every open window at once, which can crash Python on Windows.
    code = """
from PyQt6.QtWidgets import QApplication
from core.paths import FACE_MODEL_PATH
from ui import AssistantWorkerUI
def open_window():
    ui = AssistantWorkerUI(str(FACE_MODEL_PATH))
    ui._win._agent_controls.shutdown()
open_window()
print("kept" if QApplication.instance() else "released")
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[-1] == "kept"


def test_local_speech_cancellation_stays_on_owner_thread():
    from core.offline_fallback import OfflineFallbackManager
    manager = OfflineFallbackManager()
    engine = Mock()
    manager._tts_engine = engine
    manager._tts_thread_id = threading.get_ident()
    engine.iterate.side_effect = manager.cancel_speech
    engine.isBusy.return_value = True
    manager.speak("fixed fixture")
    engine.startLoop.assert_called_once_with(False)
    engine.stop.assert_called_once()
    engine.endLoop.assert_called_once()


@pytest.mark.asyncio
async def test_stop_does_not_reenqueue_blocked_old_playback():
    from main import AssistantWorkerLive
    runtime = AssistantWorkerLive.__new__(AssistantWorkerLive)
    runtime.audio_in_queue = asyncio.Queue(maxsize=1)
    runtime.audio_in_queue.put_nowait(b"queued old audio")
    runtime._interrupted = False
    task = asyncio.create_task(runtime._queue_playback(b"blocked old audio"))
    await asyncio.sleep(.02)
    assert not task.done()
    runtime._interrupted = True
    runtime.audio_in_queue.get_nowait()
    assert not await asyncio.wait_for(task, 1)
    assert runtime.audio_in_queue.empty()


def test_settings_dialog_persists_profile_and_reduced_motion(tmp_path, monkeypatch):
    from PyQt6.QtCore import QSettings, QCoreApplication, QEvent
    from PyQt6.QtWidgets import QApplication, QDialog, QComboBox, QCheckBox, QPushButton
    import widgets.agent_controls as controls_module
    from core.paths import FACE_MODEL_PATH
    from core.resource_governor import get_resource_governor
    from ui import AssistantWorkerUI
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "preferences.ini"
    governor = get_resource_governor()
    previous = None if governor._automatic else governor.mode
    monkeypatch.setattr(controls_module, "QSettings", lambda *args: QSettings(str(path), QSettings.Format.IniFormat))
    windows = []
    def choose_and_apply(dialog):
        profile = next(box for box in dialog.findChildren(QComboBox) if box.findText("PERFORMANCE") >= 0)
        profile.setCurrentText("ECO")
        reduced = next(box for box in dialog.findChildren(QCheckBox) if box.text() == "Reduce motion")
        reduced.setChecked(True)
        next(button for button in dialog.findChildren(QPushButton) if button.text() == "Apply").click()
        return 0
    monkeypatch.setattr(QDialog, "exec", choose_and_apply)
    try:
        first = AssistantWorkerUI(str(FACE_MODEL_PATH))
        windows.append(first._win)
        first._win._agent_controls.settings()
        QSettings(str(path), QSettings.Format.IniFormat).sync()
        assert path.is_file()
        assert "performance_mode=ECO" in path.read_text()
        second = AssistantWorkerUI(str(FACE_MODEL_PATH))
        windows.append(second._win)
        assert governor.mode == PerformanceMode.ECO
        assert second._win._voice_orb._reduce_motion
        assert second._win._agent_controls.floating.orb._reduce_motion
        assert second._win._agent_controls.runtime.screen.scope.value == "SCREEN OFF"
    finally:
        for window in windows:
            window._agent_controls.shutdown()
            window._tray.hide()
            window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        governor.set_mode(previous)


def test_replaced_runtime_does_not_require_cyclic_gc_for_release(monkeypatch):
    import weakref
    import main
    monkeypatch.setattr(main, "get_push_to_talk_enabled", lambda: False)
    monkeypatch.setattr(main, "get_wake_word_enabled", lambda: False)
    ui = Mock()
    first = main.AssistantWorkerLive(ui)
    reference = weakref.ref(first)
    first.stop()
    second = main.AssistantWorkerLive(ui)
    del first
    assert reference() is None
    second.stop()


def test_tray_close_and_restore_preserves_the_window():
    from PyQt6.QtWidgets import QApplication, QSystemTrayIcon
    from PyQt6.QtCore import QCoreApplication, QEvent
    from core.paths import FACE_MODEL_PATH
    from ui import AssistantWorkerUI
    app = QApplication.instance() or QApplication([])
    ui = AssistantWorkerUI(str(FACE_MODEL_PATH))
    window = ui._win
    try:
        window.close()
        app.processEvents()
        assert not window.isVisible()
        assert window._tray.isVisible()
        window._on_tray_activated(QSystemTrayIcon.ActivationReason.DoubleClick)
        app.processEvents()
        assert window.isVisible() and not window.isMinimized()
    finally:
        window._agent_controls.shutdown()
        window._tray.hide()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("tier,preference,limited", [(PerformanceMode.ECO, "AUTO", True),
    (PerformanceMode.PERFORMANCE, "ECO", True), (PerformanceMode.PERFORMANCE, "AUTO", False)])
def test_native_thread_budget_is_stable_and_preserves_user_values(monkeypatch, tier, preference, limited):
    import os
    from core.runtime_environment import configure_native_threads, NATIVE_THREAD_VARIABLES
    for name in NATIVE_THREAD_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "2")
    applied = configure_native_threads(preference, types.SimpleNamespace(hardware_tier=tier))
    assert os.environ["OPENBLAS_NUM_THREADS"] == "2"
    if limited:
        assert applied == {"OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    else:
        assert not applied and "OMP_NUM_THREADS" not in os.environ


def test_first_launch_offline_setup_and_key_recovery_preserve_settings(tmp_path, monkeypatch):
    import ui as interface
    from PyQt6.QtWidgets import QApplication, QPushButton
    from PyQt6.QtCore import QCoreApplication, QEvent
    from core.paths import FACE_MODEL_PATH
    path = tmp_path / "config" / "api_keys.json"
    monkeypatch.setattr(interface, "API_FILE", path)
    app = QApplication.instance() or QApplication([])
    ui = interface.AssistantWorkerUI(str(FACE_MODEL_PATH))
    window = ui._win
    try:
        assert not window._ready
        next(button for button in window._overlay.findChildren(QPushButton) if button.text() == "Use offline").click()
        assert window._ready and window._overlay is None
        ui.wait_for_api_key()
        saved = json.loads(path.read_text())
        assert saved["voice_mode"] == "offline" and not saved.get("gemini_api_key")
        assert window._check_config()
        saved.update({"tts_volume": 42, "custom": {"keep": True}})
        path.write_text(json.dumps(saved))
        window._show_setup()
        window._on_setup_done("fixed-fixture-key", "windows")
        recovered = json.loads(path.read_text())
        assert recovered["tts_volume"] == 42 and recovered["custom"] == {"keep": True}
        assert recovered["voice_mode"] == "offline"
        from core import secret_store  # the stored form is encrypted on Windows
        assert secret_store.reveal(recovered["gemini_api_key"]) == "fixed-fixture-key"
    finally:
        window._agent_controls.shutdown()
        window._tray.hide()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_setup_does_not_overwrite_invalid_settings(tmp_path, monkeypatch):
    import ui as interface
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QCoreApplication, QEvent
    from core.paths import FACE_MODEL_PATH
    path = tmp_path / "api_keys.json"
    path.write_text("invalid fixture document")
    monkeypatch.setattr(interface, "API_FILE", path)
    app = QApplication.instance() or QApplication([])
    ui = interface.AssistantWorkerUI(str(FACE_MODEL_PATH))
    try:
        ui._win._on_setup_done("fixture", "windows")
        assert not ui._win._ready
        assert path.read_text() == "invalid fixture document"
        assert "could not save" in ui._win._status_label.text()
    finally:
        ui._win._agent_controls.shutdown()
        ui._win._tray.hide()
        ui._win.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_finished_model_download_workers_are_deleted(tmp_path, monkeypatch):
    import time
    import weakref
    import ui as interface
    import core.offline_fallback as fallback
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QCoreApplication, QEvent
    app = QApplication.instance() or QApplication([])
    manager = fallback.ModelManager(tmp_path)
    manager.download_model = lambda key, progress_cb=None, cancel_token=None: False
    monkeypatch.setattr(fallback, "ModelManager", lambda: manager)
    overlay = interface.OfflineModelsOverlay()
    try:
        for _ in range(5):
            overlay._start_download("vosk-small-en")
            reference = weakref.ref(overlay._active_threads["vosk-small-en"])
            deadline = time.monotonic()+3
            while reference() is not None and time.monotonic() < deadline:
                app.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                time.sleep(.01)
            assert reference() is None
            assert not overlay._active_threads and not interface._MODEL_DOWNLOADS
    finally:
        interface._finish_model_downloads()
        overlay.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_model_download_shutdown_is_cooperative_and_not_owned_by_overlay(tmp_path, monkeypatch):
    import time
    import ui as interface
    import core.offline_fallback as fallback
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QCoreApplication, QEvent
    app = QApplication.instance() or QApplication([])
    import core.resource_governor
    monkeypatch.setattr(core.resource_governor, "get_resource_governor", lambda:
        types.SimpleNamespace(get_effective_policy=lambda: types.SimpleNamespace(max_expensive_operations=1)))
    manager = fallback.ModelManager(tmp_path)
    started = threading.Event()
    def download(key, progress_cb=None, cancel_token=None):
        started.set()
        while not cancel_token.is_cancelled():
            time.sleep(.01)
        return False
    manager.download_model = download
    monkeypatch.setattr(fallback, "ModelManager", lambda: manager)
    overlay = interface.OfflineModelsOverlay()
    overlay._start_download("vosk-small-en")
    worker = overlay._active_threads["vosk-small-en"]
    assert started.wait(2) and worker.parent() is None
    overlay._start_download("whisper-tiny")
    assert len(overlay._active_threads) == 1
    assert "active download" in overlay._model_cards["whisper-tiny"]["p_lbl"].text()
    overlay.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    interface._finish_model_downloads()
    assert not worker.isRunning()
    assert worker.cancel_token.is_cancelled()
    assert not interface._MODEL_DOWNLOADS
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_stopped_runtime_drops_late_user_command():
    from main import AssistantWorkerLive
    runtime = AssistantWorkerLive.__new__(AssistantWorkerLive)
    runtime._stopped = threading.Event()
    runtime._stopped.set()
    runtime._agent_control_command = Mock(side_effect=AssertionError("late command"))
    runtime._on_text_command("open calculator")
    runtime._agent_control_command.assert_not_called()


def test_offline_stop_discards_old_transcript_and_resets_before_fresh_audio(tmp_path, monkeypatch):
    import core.stt
    import core.paths
    import sounddevice
    import memory.config_manager
    from core.offline_voice import OfflineVoiceService
    model = tmp_path / "vosk-model-small-en-us-0.15" / "am"
    model.mkdir(parents=True)
    (model / "final.mdl").write_bytes(b"fixture")
    monkeypatch.setattr(core.paths, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(memory.config_manager, "get_offline_stt_backend", lambda: "vosk")
    monkeypatch.setattr(memory.config_manager, "get_input_device", lambda: "")
    from core import audio_devices
    monkeypatch.setattr(audio_devices, "resolve", lambda *args: None)
    manager, recognizer = Mock(), Mock()
    received = []
    service = OfflineVoiceService(manager, lambda text: (received.append(text), service.stop()), Mock(), lambda: True)
    calls = []
    def recognize(pcm):
        calls.append(True)
        if len(calls) == 1:
            service.cancel_speech()
            service._callback(bytes(2048), 1024, None, None)
            return "old command", True
        return "fresh command", True
    recognizer.process_chunk.side_effect = recognize
    monkeypatch.setattr(core.stt, "VoskSTT", lambda path: recognizer)
    stream = Mock()
    def create_stream(**kwargs):
        stream.start.side_effect = lambda: kwargs["callback"](bytes(2048), 1024, None, None)
        return stream
    monkeypatch.setattr(sounddevice, "RawInputStream", create_stream)
    service.start()
    assert service.join(3)
    assert received == ["fresh command"]
    recognizer.reset.assert_called_once()


@pytest.mark.asyncio
async def test_stop_permanently_cancels_tools_waiting_for_admission(monkeypatch):
    import main
    import core.resource_governor
    monkeypatch.setattr(core.resource_governor, "get_resource_governor", lambda:
        types.SimpleNamespace(get_effective_policy=lambda: types.SimpleNamespace(max_expensive_operations=1)))
    monkeypatch.setattr(main, "get_genai_types", lambda: types.SimpleNamespace(FunctionResponse=lambda **kwargs: kwargs))
    runtime = main.AssistantWorkerLive.__new__(main.AssistantWorkerLive)
    runtime._active_expensive = 1
    runtime._tool_generation = 0
    runtime._execute_tool_impl = Mock(side_effect=AssertionError("cancelled tool executed"))
    pending = asyncio.create_task(runtime._execute_tool(types.SimpleNamespace(id="fixture", name="desktop_agent")))
    await asyncio.sleep(.02)
    # Stop invalidates the queued request even if a later user request resumes
    # the shared automation control before the worker slot becomes available.
    runtime._tool_generation += 1
    runtime._active_expensive = 0
    result = await asyncio.wait_for(pending, 1)
    assert result["response"]["status"] == "stopped"
    runtime._execute_tool_impl.assert_not_called()
