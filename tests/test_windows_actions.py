"""Real reminders, keys, clicks and clipboard on an interactive Windows desktop."""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

import pytest

pytestmark = [pytest.mark.windows_integration,
              pytest.mark.skipif(os.name != "nt" or os.environ.get("AW_WINDOWS_TESTS") != "1",
                                 reason="Set AW_WINDOWS_TESTS=1 on an interactive Windows desktop")]

TITLE = "Assistant Worker action fixture"
FIXTURE = f'''
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QListWidget, QVBoxLayout, QWidget
app = QApplication([])
window = QWidget()
window.setWindowTitle("{TITLE}")
layout = QVBoxLayout(window)
label = QLabel("Waiting")
layout.addWidget(label)
source, body = QLineEdit("copied words"), QLineEdit()
source.setAccessibleName("Source")
body.setAccessibleName("Body")
body.returnPressed.connect(lambda: label.setText("Entered"))
layout.addWidget(source)
layout.addWidget(body)
files = QListWidget()
files.addItem("Report")
files.itemDoubleClicked.connect(lambda item: label.setText("Opened"))
files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
files.customContextMenuRequested.connect(lambda point: label.setText("Menu"))
layout.addWidget(files)
QShortcut(QKeySequence("Ctrl+S"), window).activated.connect(lambda: label.setText("Saved"))
window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
window.resize(420, 320)
window.show()
window.raise_()
window.activateWindow()
body.setFocus()
QTimer.singleShot(60000, app.quit)
app.exec()
'''


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    import win32gui
    from core import confirm
    from core.agent_runtime import AgentRuntime
    from core.screen_context import ScreenScope
    script = tmp_path / "fixture.py"
    script.write_text(FIXTURE, encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(100):
            handle = win32gui.FindWindow(None, TITLE)
            if handle and win32gui.GetForegroundWindow() == handle:
                break
            time.sleep(.1)
        else:
            pytest.skip("Windows foreground activation denied on this desktop")
        asked = []
        monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: asked.append((title, detail, run)) or "")
        value = AgentRuntime()
        value.screen.set_scope(ScreenScope.WINDOW)
        value.asked = asked
        yield value
    finally:
        process.terminate()
        process.wait(timeout=5)


def act(runtime, kind, target, expected=""):
    """Run one action, pressing Confirm when it asks."""
    action = {"type": kind, "target": target, "timeout": 15}
    if expected:
        action.update(verification="element_present", expected_result=expected)
    result = json.loads(runtime.run(action))
    if result["status"] == "confirmation":
        return runtime.asked.pop()[2]()
    assert result["status"] == "completed", result["message"]
    return result["message"]


def test_keys_clicks_and_clipboard(runtime):
    ok = "Result verified in the current window."
    assert act(runtime, "PressKey", "enter", "Entered") == ok
    assert act(runtime, "Hotkey", "ctrl+s", "Saved") == ok
    assert act(runtime, "DoubleClickElement", "Report", "Opened") == ok
    assert act(runtime, "RightClickElement", "Report", "Menu") == ok
    assert act(runtime, "Copy", "Source") == "Copied to the clipboard."
    assert act(runtime, "Paste", "Body") == ok
    from core.input_keys import clipboard_text
    assert clipboard_text() == "copied words"


@pytest.fixture
def reminders(tmp_path, monkeypatch):
    from actions import reminder
    from core import planner
    monkeypatch.setattr(planner, "PLANNER_FILE", tmp_path / "planner.json")
    monkeypatch.setattr(reminder, "_scripts_dir", lambda: tmp_path)
    yield reminder
    for item in planner.items("reminders"):
        reminder._unschedule(item["job"])


@pytest.mark.parametrize("repeat", ["none", "daily", "weekdays", "weekly", "monthly"])
def test_windows_accepts_lists_and_removes_each_reminder(reminders, repeat):
    from core import planner

    def known(job):
        return subprocess.run(["schtasks", "/Query", "/TN", job], capture_output=True).returncode == 0
    start = (datetime.now() + timedelta(days=40)).replace(day=5, hour=9, minute=0, second=0, microsecond=0)
    if start <= datetime.now():
        start += timedelta(days=31)
    assert reminders.create("it's <Tom & Ana>", start, repeat).startswith("Reminder set")
    (item,) = planner.items("reminders")
    assert known(item["job"])
    assert reminders.cancel(item).startswith("Cancelled")
    assert not known(item["job"]) and planner.items("reminders") == []


def test_a_due_reminder_really_runs(reminders, tmp_path, monkeypatch):
    marker = tmp_path / "fired.txt"

    def script(task_name, message, os_name, repeat="none"):
        path = tmp_path / f"{task_name}.py"
        path.write_text(f"open({str(marker)!r}, 'w', encoding='utf-8').write({message!r})", encoding="utf-8")
        return path
    monkeypatch.setattr(reminders, "_write_notify_script", script)
    assert reminders.create("ünï 🙂", datetime.now() + timedelta(seconds=20)).startswith("Reminder set")
    deadline = time.monotonic() + 90
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(1)
    time.sleep(.5)
    assert marker.exists(), "The scheduled task did not run"
    assert marker.read_text(encoding="utf-8") == "ünï 🙂"


def test_mark_and_pointer_find_the_monitor():
    from PyQt6.QtWidgets import QApplication
    from widgets.screens import Placement
    app = QApplication.instance() or QApplication([])
    place = Placement.of((200, 200, 240, 240))
    assert place is not None
    ratio = app.primaryScreen().devicePixelRatio()
    assert abs(place.local(200, 200).x() - 200 / ratio) < 1


def test_live_weather_answers():
    from core.weather import today
    report = today("London", timeout=15)
    if not report:
        pytest.skip("Open-Meteo could not be reached")
    assert report.startswith("Weather in London")


def test_exits_cleanly_every_time():
    """The exit crash was random, about one in six, so one clean exit proves nothing."""
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    code = """
import main
from core.paths import FACE_MODEL_PATH
ui = main.AssistantWorkerUI(str(FACE_MODEL_PATH))
runtime = main.AssistantWorkerLive(ui)
runtime.stop()
ui._win._agent_controls.shutdown()
ui._win._tray.hide()
"""

    def leave(_):
        return subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1],
                              capture_output=True, text=True, errors="replace", timeout=90)
    with ThreadPoolExecutor(4) as pool:
        failed = [r for r in pool.map(leave, range(40)) if r.returncode]
    assert not failed, f"{len(failed)} of 40 crashed: {failed[0].returncode} {failed[0].stderr[-800:]}"
