"""Temporary: what the windows look like on real Windows, printed as text for whoever cannot download files."""
import base64
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SCALE, WANTED = sys.argv[1] if len(sys.argv) > 1 else "1", sys.argv[2:]
if SCALE != "1":
    os.environ["QT_SCALE_FACTOR"] = SCALE
os.environ["LOCALAPPDATA"] = os.environ["APPDATA"] = tempfile.mkdtemp()

import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402

mode = win32api.EnumDisplaySettings(None, win32con.ENUM_CURRENT_SETTINGS)
mode.PelsWidth, mode.PelsHeight = 1920, 1080
mode.Fields = win32con.DM_PELSWIDTH | win32con.DM_PELSHEIGHT
print("screen", win32api.ChangeDisplaySettings(mode, 0), win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1))

from core.paths import CONFIG_FILE, FACE_MODEL_PATH  # noqa: E402
CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
CONFIG_FILE.write_text(json.dumps({"os_system": "windows", "gemini_api_key": "x", "user_name": "Sam"}))

from PIL import Image  # noqa: E402
from PyQt6.QtCore import QBuffer, QEventLoop, QSettings, QTimer  # noqa: E402
from PyQt6.QtGui import QFontDatabase, QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
import widgets.agent_controls as agent_controls  # noqa: E402
import widgets.live_bar as live_bar  # noqa: E402
import widgets.share_frame as share_frame  # noqa: E402

prefs = str(Path(os.environ["APPDATA"]) / "prefs.ini")
agent_controls.QSettings = lambda *_: QSettings(prefs, QSettings.Format.IniFormat)
live_bar.hide_from_capture = share_frame.hide_from_capture = lambda widget: None  # only here: they are to be seen
import ui  # noqa: E402
from widgets.conversation_log import ASSISTANT, YOU  # noqa: E402
from widgets.screens import visible_edges  # noqa: E402

app = QApplication.instance() or QApplication([])
print("fonts", sorted(name for name in QFontDatabase.families() if name.startswith("Segoe")))
print("scheme", app.styleHints().colorScheme(), "ratio", app.primaryScreen().devicePixelRatio(), "windows", sys.getwindowsversion())


def settle(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(.004)


def emit(name, picture):
    image = picture if isinstance(picture, QImage) else picture.toImage()
    store = QBuffer()
    store.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(store, "PNG")
    small, whole = io.BytesIO(), image.width() >= 1900 and image.height() <= 1100
    Image.open(io.BytesIO(bytes(store.data()))).convert("RGB").save(
        small, *(("JPEG",) if whole else ("PNG", )), **({"quality": 88} if whole else {"optimize": True}))
    text = base64.b64encode(small.getvalue()).decode()
    print(f"@@{name}", image.width(), image.height(), len(text))
    for start in range(0, len(text), 2000):
        print("@" + text[start:start + 2000])
    print("@@end", flush=True)


def on_top(widget, *place):
    if place:
        widget.move(*place)
    win32gui.SetWindowPos(int(widget.winId()), win32con.HWND_TOPMOST, 0, 0, 0, 0,
                          win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
    widget.activateWindow()


def screen(name, *windows, pad=0):
    """As it is on the screen, with title bars, shadows and what lies behind."""
    if WANTED and name not in WANTED:
        return
    settle(.3)
    if windows:
        boxes = [visible_edges(int(one.winId())) for one in windows]
        left, top = min(b[0] for b in boxes) - pad, min(b[1] for b in boxes) - pad
        right, bottom = max(b[2] for b in boxes) + pad, max(b[3] for b in boxes) + pad
    else:
        left, top, right, bottom = 0, 0, win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1)
    left, top = max(0, left), max(0, top)
    ratio = app.primaryScreen().devicePixelRatio()
    emit(name, app.primaryScreen().grabWindow(0, int(left / ratio), int(top / ratio), int((right - left) / ratio),
                                              int((bottom - top) / ratio)))


def sharp(name, window):
    """The window alone, at twice the size."""
    if WANTED and name not in WANTED:
        return
    settle(.1)
    image = QImage(window.size() * 2, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(2)
    window.render(image)
    emit(name, image)


def sound(window, seconds, level=.7):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        now = time.monotonic()
        for orb in window._orbs():
            orb.set_audio_level(level * (.55 + .45 * math.sin(now * 9)))
        settle(.015)


def new(ready=True):
    window = ui.AssistantWorkerWindow(str(FACE_MODEL_PATH))
    window._ready = ready
    window.show()
    print("opens at", window.frameGeometry().getRect(), "in", app.primaryScreen().availableGeometry().getRect())
    on_top(window)
    return window


def titles():
    found = {}

    def one(handle, _):
        if win32gui.IsWindowVisible(handle) and win32gui.GetWindowText(handle):
            found[handle] = win32gui.GetWindowText(handle)
        return True  # anything else ends the search
    win32gui.EnumWindows(one, None)
    return found


def titled(part):
    return [handle for handle, title in titles().items() if part in title]


def another_app(path):
    """Notepad with a file, or else a plain window from another program."""
    started = [subprocess.Popen(["notepad.exe", str(path)])]
    for seconds in range(40):
        settle(.5)
        if titled("Report March"):
            print("notepad after", seconds / 2)
            return started, titled("Report March")[0]
    print("no notepad", started[0].poll(), titles(), flush=True)
    code = ("import sys, tkinter as t; r = t.Tk(); r.title('Report March'); x = t.Text(r, font=('Consolas', 13), bd=0, "
            "padx=16, pady=12); x.insert('1.0', open(sys.argv[1]).read()); x.pack(fill='both', expand=1); r.mainloop()")
    started.append(subprocess.Popen([sys.executable, "-c", code, str(path)]))
    for _ in range(30):
        settle(.3)
        if titled("Report March"):
            break
    return started, titled("Report March")[0]


def close(window):
    window._is_quitting = True
    window._agent_controls.shutdown()
    window._tray.hide()
    window.close()
    window.deleteLater()
    settle(.05)


def pace(name, seconds, start, sounds=()):
    """How often the line is painted, and the longest wait between two pictures."""
    from widgets.horizon import Horizon
    times, real, loop, feed = [], Horizon.paintEvent, QEventLoop(), QTimer()

    def counted(self, event):
        times.append(time.perf_counter())
        real(self, event)
    Horizon.paintEvent = counted
    feed.timeout.connect(lambda: [orb.set_audio_level(.4 + .4 * math.sin(time.monotonic() * 9)) for orb in sounds])
    feed.start(50)
    begin = time.perf_counter()
    start()
    QTimer.singleShot(int(seconds * 1000), loop.quit)
    loop.exec()
    feed.stop()
    Horizon.paintEvent = real
    gaps = sorted(b - a for a, b in zip(times, times[1:]))
    print(f"pace {name}: {len(times)} pictures in {seconds} s, first after {(times[0] - begin) * 1000:.0f} ms, "
          f"usual gap {gaps[len(gaps) // 2] * 1000:.0f} ms, longest {gaps[-1] * 1000:.0f} ms", flush=True)


def talk(window):
    window._log.add(YOU, "What is on my list for tomorrow?")
    window._log.add(ASSISTANT, "Two things: the dentist at 9:30, and sending the report to Dana. "
                               "Shall I remind you an hour before the dentist?")
    window._log.add(YOU, "Yes please, and open the report so I can check the numbers first.")
    window._log.set_live(ASSISTANT, "Done. The reminder is set for 8:30, and I am opening the report")


# ── For the readme: the window alone, with this scale's real pixels ──────────
if WANTED == ["docs"]:
    from PyQt6.QtCore import Qt
    from widgets import stage
    stage.outlook = lambda now=None: "Next: Dentist, tomorrow at 9:30. You have 3 open tasks."
    for look in ("Dark", "Light"):
        QSettings(prefs, QSettings.Format.IniFormat).setValue("theme", look)
        w = ui.AssistantWorkerWindow(str(FACE_MODEL_PATH))
        w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w._ready = True
        w.show()
        w.resize(980, 640)
        w._apply_mode("CLOUD")
        w._apply_state("LISTENING")
        settle(1.3)
        sound(w, .8, .5)
        emit(f"doc_home_{look}", w.grab())
        talk(w)
        settle(.5)
        w._apply_state("SPEAKING")
        sound(w, 1)
        emit(f"doc_talk_{look}", w.grab())
        close(w)
    sys.exit()

# ── The first start, with the title bar as Windows paints it by itself ───────
config = CONFIG_FILE.read_text()
CONFIG_FILE.unlink()
if not WANTED or "plain_bar" in WANTED:
    ours, ui.own_title_bar = ui.own_title_bar, lambda window: None
    w = new(ready=False)
    settle(1)
    screen("plain_bar", w)
    close(w)
    ui.own_title_bar = ours
w = new(ready=False)
settle(1)
screen("first", w)
close(w)
CONFIG_FILE.write_text(config)

if not WANTED:
    w = ui.AssistantWorkerWindow(str(FACE_MODEL_PATH))
    w._ready = True
    pace("opening", 1, w.show)
    w._apply_mode("CLOUD")
    w._apply_state("LISTENING")
    pace("listening", 2, lambda: None, w._orbs())
    talk(w)
    w._apply_state("SPEAKING")
    pace("speaking", 2, lambda: None, w._orbs())
    w._agent_controls.show_floating()
    pace("speaking, bar and window", 2, lambda: None, w._orbs())
    close(w)

for look in ("Dark", "Light"):
    QSettings(prefs, QSettings.Format.IniFormat).setValue("theme", look)
    w = new()
    w._apply_mode("CLOUD")
    w._apply_state("LISTENING")
    settle(1.5)
    screen(f"home_{look}", w)
    sharp(f"home2_{look}", w)
    w._toggle_settings()
    settle(.4)
    screen(f"settings_{look}", w)
    w._escape()
    talk(w)
    settle(.5)
    w._apply_state("SPEAKING")
    sound(w, 1)
    screen(f"speaking_{look}", w)
    sharp(f"speaking2_{look}", w)
    w.on_remote_clicked = lambda: ("https://192.168.1.24:8000", "K7PXQ4", "https://192.168.1.24:8000/login#K7PXQ4",
                                   "192.168.1.24:8001")
    w._open_remote()
    settle(.4)
    screen(f"phone_{look}", w)
    w._escape()
    w._agent_controls.live.click()
    settle(.4)
    screen(f"agree_{look}", w)
    begin = time.perf_counter()
    for n in range(20):
        ui.own_title_bar(w, n / 20)
    print(f"title bar {(time.perf_counter() - begin) * 50:.2f} ms a step", flush=True)
    w._escape()
    if look == "Dark" and (not WANTED or {"live_acting", "live_doc", "provider"} & set(WANTED)):
        from core import planner
        from widgets.ai_provider_dialog import ProviderDialog
        from widgets.planner_dialog import open_planner
        from widgets.privacy_dialog import PrivacyDialog
        for task in ("Send the report to Dana", "Book the train to Leeds", "Buy milk"):
            planner.add_task(task)
        for name, dialog in (("planner", open_planner(w)), ("provider", ProviderDialog(w)),
                             ("privacy", PrivacyDialog(w._agent_controls, agent_controls.QSettings))):
            dialog.show()
            print(name, "opens at", dialog.frameGeometry().getRect())
            on_top(dialog)
            screen(name, dialog)
            dialog.close()

        # Live control over another app: the frame, the bar, a task and a question.
        note = Path(os.environ["APPDATA"]) / "Report March.txt"
        note.write_text("Report for March\n\nJanuary    12,400\nFebruary   11,950\nMarch      13,220\n\nTotal:\n")
        apps, other = another_app(note)
        controls = w._agent_controls
        w.showMinimized()
        win32gui.SetWindowPos(other, win32con.HWND_TOPMOST, 420, 120, 1000, 640, 0)
        win32gui.SetWindowPos(other, win32con.HWND_NOTOPMOST, 420, 120, 1000, 640, 0)
        try:
            win32gui.SetForegroundWindow(other)
        except Exception as problem:
            print("foreground", problem)
        for handle, title in titles().items():
            if "GitHub" in title:  # the console of the build machine, behind the other app
                win32gui.ShowWindow(handle, win32con.SW_SHOWMINNOACTIVE)
        for _ in range(6 if "live_doc" in WANTED else 0):  # larger letters in Notepad
            for key, up in ((win32con.VK_CONTROL, 0), (0xBB, 0), (0xBB, 2), (win32con.VK_CONTROL, 2)):
                win32api.keybd_event(key, 0, up, 0)
        settle(1)
        controls.show_floating()
        settle(.6)
        screen("live_ready")
        controls.start_live()
        w._apply_state("LISTENING")
        controls.floating.caption("you", "add up the three months and write the total at the end")
        sound(w, 3, .8)
        print("sees", controls.chip.text(), controls.runtime.screen.scope)
        screen("live_listening")
        if "live_doc" in WANTED:
            ratio = app.primaryScreen().devicePixelRatio()
            emit("live_doc", app.primaryScreen().grabWindow(0, *(int(n / ratio) for n in (360, 66, 1200, 966))))
        controls._set_task("Typing the total under the March figures", 2, 4, False)
        w._apply_state("ACTING")
        settle(1)
        screen("live_acting")
        controls._set_task(None)
        w._show_confirm_banner("Send message", "To: Dana\nPlatform: Outlook\nHi Dana, here is the report for March.")
        settle(.8)
        screen("live_question")
        w._hide_confirm_banner()
        controls.floating.collapse()
        settle(.7)
        screen("live_orb")
        controls.type_here()
        settle(.5)
        screen("command")
        controls.command_bar.dismiss()
        controls.runtime.set_scope(agent_controls.ScreenScope.OFF)
        settle(.5)
        for one in apps:
            one.kill()
    close(w)
print("done")
