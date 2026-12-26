"""Real interactive desktop tests, isolated from the user's applications."""
import os
import subprocess
import sys
import time
import pytest

pytestmark = [pytest.mark.windows_integration,
              pytest.mark.skipif(os.name != "nt" or os.environ.get("AW_WINDOWS_TESTS") != "1",
                                 reason="Set AW_WINDOWS_TESTS=1 on an interactive Windows desktop")]


def test_real_uia_lookup_invoke_and_password_redaction(tmp_path):
    import win32gui
    from core.windows_context import WindowsContextProvider
    from core.screen_context import ScreenScope, PrivacyPolicy, resolve_reference, ScreenContextEngine
    from core.agent_actions import ActionExecutor, Action, ActionType
    from core.agent_runtime import DesktopAdapter
    fixture = tmp_path / "uia_fixture.py"
    fixture.write_text('''
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton, QLineEdit, QLabel
from PyQt6.QtCore import QTimer
app=QApplication([])
window=QWidget()
window.setWindowTitle("Assistant Worker UIA integration fixture")
layout=QVBoxLayout(window)
label=QLabel("Waiting")
layout.addWidget(label)
button=QPushButton("Continue")
button.clicked.connect(lambda: label.setText("Verified result"))
layout.addWidget(button)
secret=QLineEdit()
secret.setEchoMode(QLineEdit.EchoMode.Password)
secret.setText("never-disclose-this-value")
secret.setAccessibleName("Protected entry")
layout.addWidget(secret)
window.resize(420,220)
window.show()
window.raise_()
window.activateWindow()
QTimer.singleShot(20000,app.quit)
app.exec()
''', encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(fixture)], creationflags=subprocess.CREATE_NO_WINDOW)
    previous = win32gui.GetForegroundWindow()
    try:
        hwnd = 0
        for _ in range(50):
            hwnd = win32gui.FindWindow(None, "Assistant Worker UIA integration fixture")
            if hwnd and win32gui.IsWindowVisible(hwnd) and win32gui.GetForegroundWindow() == hwnd:
                break
            time.sleep(.1)
        assert hwnd, "Fixture window did not start"
        if win32gui.GetForegroundWindow() != hwnd:
            pytest.skip("Windows foreground activation denied on this desktop")
        provider = WindowsContextProvider()
        context = provider.observe(ScreenScope.WINDOW, PrivacyPolicy())
        assert context.window_handle == hwnd
        assert context.active_process.lower().startswith("python")
        assert "never-disclose" not in str(context.public())
        assert any(e.password for e in context.visible_elements)
        assert resolve_reference(context, "Continue").role == "Button"
        screen = ScreenContextEngine(provider)
        screen.set_scope(ScreenScope.WINDOW)
        executor = ActionExecutor(screen, DesktopAdapter(screen))
        result = executor.execute(Action(ActionType.ClickElement, "Continue", timeout=10,
                                         verification="element_present", expected_result="Verified result"))
        assert result.verified, result.message
    finally:
        process.terminate()
        process.wait(timeout=5)
        if win32gui.IsWindow(previous):
            try:
                win32gui.SetForegroundWindow(previous)
            except Exception:
                pass


def test_real_foreground_metadata_and_uia_root():
    import win32gui
    from core.windows_context import WindowsContextProvider, com_thread
    with com_thread():
        from pywinauto import Desktop
        provider = WindowsContextProvider()
        metadata = provider.metadata()
        assert metadata.window_handle == win32gui.GetForegroundWindow()
        assert metadata.process_id > 0 and metadata.dpi > 0
        root = Desktop(backend="uia").window(handle=metadata.window_handle).wrapper_object()
        assert root.element_info.process_id == metadata.process_id


def test_line_surrounds_a_real_window_without_getting_in_the_way(app, tmp_path):
    import ctypes
    import win32gui
    from PIL import ImageGrab
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QWidget
    from theme import C
    from widgets import motion
    from widgets.screens import visible_edges
    from widgets.share_frame import ShareFrame
    title = "Assistant Worker frame fixture"
    script = tmp_path / "frame_fixture.py"
    script.write_text(f'''
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import QTimer
app = QApplication([])
window = QWidget()
window.setWindowTitle("{title}")
window.setGeometry(200, 160, 420, 300)
window.show()
window.raise_()
window.activateWindow()
QTimer.singleShot(30000, app.quit)
app.exec()
''', encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(script)], creationflags=subprocess.CREATE_NO_WINDOW)
    motion.set_reduced(True)
    frame = ShareFrame(QWidget(), QWidget())

    def around():
        app.processEvents()
        return [win32gui.GetWindowRect(int(side.winId())) for side in frame.edges() if side.isVisible()]
    try:
        for _ in range(100):
            shared = win32gui.FindWindow(None, title)
            if shared and win32gui.GetForegroundWindow() == shared:
                break
            time.sleep(.1)
        else:
            pytest.skip("Windows foreground activation denied on this desktop")
        time.sleep(.4)  # Windows lets a new window grow into its place
        frame.follow(shared)
        sides = around()
        assert len(sides) == 4
        left, top, right, bottom = visible_edges(shared)
        outer = (min(side[0] for side in sides), min(side[1] for side in sides),
                 max(side[2] for side in sides), max(side[3] for side in sides))
        for seen, line in ((left, outer[0]), (top, outer[1]), (-right, -outer[2]), (-bottom, -outer[3])):
            assert 0 < seen - line < 12, (outer, (left, top, right, bottom))
        own = {int(side.winId()) for side in frame.edges()}
        for box in sides:
            assert win32gui.WindowFromPoint(((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)) not in own
        for handle in own:
            hidden_from = ctypes.c_ulong()
            assert ctypes.windll.user32.GetWindowDisplayAffinity(ctypes.c_void_p(handle), ctypes.byref(hidden_from))
            assert hidden_from.value == 0x11
        colours = {colour for _, colour in ImageGrab.grab(bbox=outer).convert("RGB").getcolors(1 << 24)}
        assert QColor(C.PRI).getRgb()[:3] not in colours, "it must not show up in the assistant's own pictures"
        frame._watch.stop()  # from here on it looks only when the test tells it to
        win32gui.MoveWindow(shared, 260, 200, 460, 320, True)
        time.sleep(.3)
        frame._look()
        assert not around()
        frame._look()
        assert len(around()) == 4 and around() != sides
    finally:
        frame.follow(None)
        process.terminate()
        process.wait(timeout=5)


def test_real_error_label_is_diagnosed_and_a_picture_point_lands_on_its_button(tmp_path, monkeypatch):
    import io
    import warnings
    import win32gui
    import numpy as np
    from PIL import Image, ImageGrab
    from actions import computer_control
    from core import screen_insight
    from core.screen_context import PrivacyPolicy, ScreenContextEngine, ScreenScope, resolve_reference
    from core.windows_context import WindowsContextProvider
    title = "Assistant Worker diagnosis fixture"
    fixture = tmp_path / "diagnosis_fixture.py"
    fixture.write_text(f'''
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton, QLabel
from PyQt6.QtCore import QTimer
app=QApplication([])
window=QWidget()
window.setWindowTitle("{title}")
layout=QVBoxLayout(window)
layout.addWidget(QLabel("Import failed: module shop was not found"))
layout.addWidget(QPushButton("Retry"))
window.resize(420,220)
window.show()
window.raise_()
window.activateWindow()
QTimer.singleShot(30000,app.quit)
app.exec()
''', encoding="utf-8")
    process = subprocess.Popen([sys.executable, str(fixture)], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(100):
            hwnd = win32gui.FindWindow(None, title)
            if hwnd and win32gui.GetForegroundWindow() == hwnd:
                break
            time.sleep(.1)
        else:
            pytest.skip("Windows foreground activation denied on this desktop")
        time.sleep(.4)
        screen = ScreenContextEngine(WindowsContextProvider(), PrivacyPolicy())
        screen.set_scope(ScreenScope.WINDOW)
        started = time.perf_counter()
        context = screen.observe(force=True)
        read_ms = (time.perf_counter() - started) * 1000
        assert screen_insight.errors(context) == ["Import failed: module shop was not found"], context.public()
        started = time.perf_counter()
        pictured = screen.observe(force=True, screenshot=True)
        picture_ms = (time.perf_counter() - started) * 1000
        assert pictured.screenshot, pictured.privacy_flags
        button = resolve_reference(pictured, "Retry")
        # Where the button's own pixels are inside the picture, found without the code under test.
        picture = Image.open(io.BytesIO(pictured.screenshot)).convert("L")
        width, height = picture.size
        crop = ImageGrab.grab(bbox=button.bounds, all_screens=True).convert("L")
        whole, part = np.asarray(picture, dtype=np.int16), np.asarray(crop, dtype=np.int16)
        rows, columns = part.shape
        _, row, column = min((np.abs(whole[y:y + rows, x:x + columns] - part).mean(), y, x)
                             for y in range(height - rows + 1) for x in range(width - columns + 1))
        in_picture = (column + columns // 2, row + rows // 2)
        assert win32gui.GetClientRect(hwnd)[2:] == (width, height), "the picture is the inside of the window"
        monkeypatch.setattr(computer_control, "_screen", lambda: screen)
        monkeypatch.setattr(computer_control, "_get_api_key", lambda: "not-used")
        monkeypatch.setattr(computer_control, "_locate", lambda *a: in_picture)
        x, y = computer_control._screen_find("Retry")
        assert button.bounds[0] <= x < button.bounds[2] and button.bounds[1] <= y < button.bounds[3]
        warnings.warn(f"MEASURE controls_read_ms={read_ms:.0f} with_picture_ms={picture_ms:.0f} "
                      f"picture={width}x{height}")
    finally:
        process.terminate()
        process.wait(timeout=5)
