"""Offline packaging/UI smoke check. Does not start voice, network or observation."""
import json
import sys
from pathlib import Path


def smoke_test(runtime_factory=None):
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QTimer
    from core.paths import FACE_MODEL_PATH, resource_path
    from ui import AssistantWorkerUI
    from core.action_loader import discover_actions
    from core.agent_runtime import get_runtime
    app = QApplication.instance() or QApplication([])
    ui = AssistantWorkerUI(str(FACE_MODEL_PATH))
    runtime = runtime_factory(ui) if runtime_factory else None
    ui.muted = True
    ui.set_cloud_mode("OFFLINE")
    registry = discover_actions(resource_path("actions"), logger=lambda message: None, lazy=True)
    assert "desktop_agent" in registry.names(), "Desktop agent missing from bundle"
    from core import live_speech, planner, planner_commands, pointer, weather  # noqa: F401 - must be in the bundle
    from widgets import agent_pointer, planner_dialog, result_cards, settings_panel, voice_panel, window_header  # noqa: F401
    listed = registry.run("planner", {"action": "list_tasks"})
    assert "task" in listed.lower() and "failed" not in listed.lower(), f"Planner does not run: {listed}"
    assert get_runtime().screen.scope.value == "SCREEN OFF"
    result = {"ui": True, "desktop_agent": True, "screen": "off", "voice_started": False,
              "runtime_constructed": runtime is not None}
    if "--voice-providers" in sys.argv:
        import vosk
        import pyttsx3
        from win32com.client import Dispatch
        assert Dispatch("SAPI.SpVoice") is not None
        result["vosk_native_library"] = True
        result["sapi_provider"] = True
    def finish():
        if "--screenshot" in sys.argv:
            path = Path(sys.argv[sys.argv.index("--screenshot")+1]).resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            assert ui._win.grab().save(str(path))
        if "--report" in sys.argv:
            path = Path(sys.argv[sys.argv.index("--report")+1]).resolve()
            path.write_text(json.dumps(result), encoding="utf-8")
        if runtime:
            runtime.stop()
        app.quit()
    QTimer.singleShot(1800 if "--screenshot" in sys.argv else 600, finish)  # a picture waits for the opening to end
    app.exec()
    return 0
