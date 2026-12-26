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
    # Loaded only when they are needed. A build that left one out would fail in front of the user.
    from core import autostart, live_speech, planner, planner_commands, pointer, weather, wake_word  # noqa: F401
    from widgets import (  # noqa: F401
        agent_pointer, audio_sheet, clipboard_card, live_bar, look_sheet, memory_sheet, models_sheet, phone_sheet,
        planner_dialog, plugins_sheet, privacy_dialog, question_sheet, result_cards, settings_panel, setup_sheet,
        share_frame, voice_panel, window_header)
    from widgets import workspace  # noqa: F401
    ran = {}
    for tool, parameters in (("projects", {"action": "list"}), ("documents", {"action": "list"}),
                             ("research", {"action": "history"}), ("background_tasks", {"action": "status"}),
                             ("coding", {"action": "inspect"}), ("agent_team", {"action": "list"}),
                             ("email_draft", {"action": "read"}), ("calendar_events", {"action": "list"}),
                             ("workflows", {"action": "list"}), ("services", {"action": "list"}),
                             ("productivity", {"action": "priorities"})):
        ran[tool] = str(registry.run(tool, parameters))
        # Running a tool imports all it is built from: a module left out of the build shows here.
        assert not ran[tool].startswith(("Tool '", "Action '")), f"{tool} does not run: {ran[tool]}"
    from core.documents import extract, tables, answers  # noqa: F401
    from core.research import engine, fetch  # noqa: F401
    from core.workflows import builtin, run, scheduler  # noqa: F401
    from core.integrations import manager
    expected = {"github", "gmail", "google_calendar", "google_drive", "notion", "outlook_calendar", "outlook_mail",
                "slack"}
    assert expected <= set(manager.services()), f"Connectors missing from the build: {expected - set(manager.services())}"
    page = resource_path("dashboard/static")
    if page.is_dir():  # the small build cannot be controlled from a phone
        missing = {"app.html", "login.html", "look.css", "line.js", "icon.png"} - {file.name for file in page.iterdir()}
        assert not missing, f"The page for the phone lacks {sorted(missing)}"
    listed = registry.run("planner", {"action": "list_tasks"})
    assert "task" in listed.lower() and "failed" not in listed.lower(), f"Planner does not run: {listed}"
    assert get_runtime().screen.scope.value == "SCREEN OFF"
    result = {"ui": True, "desktop_agent": True, "screen": "off", "voice_started": False,
              "phone_page": page.is_dir(), "runtime_constructed": runtime is not None}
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
