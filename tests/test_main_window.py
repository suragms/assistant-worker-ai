"""The main window: its opening, the home screen, the message box, the voice states and the settings."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QBuffer, QEvent, QMimeData, QPointF, QRect, Qt, QUrl
from PyQt6.QtGui import QColor, QDropEvent, QKeyEvent, QMouseEvent, QPixmap
from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget

from core import autostart, planner, wake_word
from widgets import motion, stage
from widgets.conversation_log import ASSISTANT, NOTE, YOU
from widgets.sheet import Sheet, open_sheets
from widgets.stage import Stage, greeting


def press(widget, key, modifiers=Qt.KeyboardModifier.NoModifier, text=""):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(widget, QKeyEvent(kind, key, modifiers, text))


# ── On any screen ────────────────────────────────────────────────────────────

TITLE_BAR = 32
# A large monitor, a laptop at 125 and at 150 percent, the taskbar at the left, and one beside the first.
SCREENS = [QRect(0, 0, 1920, 1032), QRect(0, 0, 1093, 566), QRect(0, 0, 1280, 672),
           QRect(62, 0, 1304, 768), QRect(-1280, 40, 911, 464)]


@pytest.mark.parametrize("screen", SCREENS)
def test_the_window_opens_inside_the_screen(ui, screen):
    window = ui._win
    window._open_inside(screen)
    assert screen.contains(window.geometry().adjusted(0, -TITLE_BAR, 0, 0))
    assert window.minimumHeight() <= window.height() and window.minimumWidth() <= window.width()
    if screen.width() > 1500:
        assert (window.width(), window.height()) == (1240, 800)


def test_the_window_fits_the_screen_it_starts_on(window, app):
    assert app.primaryScreen().availableGeometry().contains(window.geometry().adjusted(0, -TITLE_BAR, 0, 0))


@pytest.mark.parametrize("name", ["planner", "provider", "privacy"])
def test_a_dialog_fits_a_small_screen_and_keeps_its_buttons_in_sight(window, app, monkeypatch, tmp_path, name):
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QPushButton
    from widgets import ai_provider_dialog, planner_dialog, privacy_dialog, ui_kit
    small = SCREENS[1]
    monkeypatch.setattr(ui_kit.Dialog, "screen", lambda self: SimpleNamespace(availableGeometry=lambda: small))
    make = {"planner": lambda: planner_dialog.open_planner(window),
            "provider": lambda: ai_provider_dialog.ProviderDialog(window),
            "privacy": lambda: privacy_dialog.PrivacyDialog(
                window._agent_controls, lambda: QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat))}
    dialog = make[name]()
    dialog.show()
    app.processEvents()
    assert dialog.height() + TITLE_BAR <= small.height()
    last = [button for button in dialog.findChildren(QPushButton) if button.text() in ("Close", "Save", "Apply")]
    assert len(last) == 1 and dialog.rect().contains(last[0].geometry())
    dialog.close()


# ── Opening and home ─────────────────────────────────────────────────────────

@pytest.fixture
def home(app, monkeypatch):
    monkeypatch.setattr(stage, "_OPENING", 160)
    monkeypatch.setattr(stage, "_DOCKING", 80)
    monkeypatch.setattr(motion, "_frame_gap", lambda: 0)
    widget = Stage(QWidget())
    widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    widget.resize(980, 520)
    yield widget
    widget.hide()
    widget.deleteLater()


def test_opening_starts_when_it_can_be_seen_and_ends_with_everything_in_place(home, wait_for):
    assert home._opened == 0
    home.show()
    seen = []
    assert wait_for(lambda: seen.append(home._opened) or home._opened == 1)
    assert len(set(seen)) > 3  # it was shown on the way, not only at the end
    assert home._animation is None  # nothing keeps running
    assert all(part.isVisible() for part in (home.greeting, home.outlook, home.state, *home.ideas))


def test_first_words_end_the_opening_and_take_the_stage(home, wait_for):
    home.show()
    assert wait_for(lambda: 0 < home._opened < 1)
    home.dock()
    assert home._opened == 1 and home.body.isVisible()
    assert wait_for(lambda: home._down == 1)
    assert not home.greeting.isVisible() and not any(idea.isVisible() for idea in home.ideas)
    assert home.line.geometry().bottom() <= home.height() and home.line.y() > home.height() * .8
    assert home.body.height() <= home.line.geometry().center().y()


def test_without_motion_everything_is_there_at_once(home, wait_for):
    motion.set_reduced(True)
    home.show()
    assert wait_for(lambda: home._opened == 1, .5) and home._animation is None
    home.dock()
    assert home._down == 1


def test_greeting_follows_the_clock_and_the_name():
    from datetime import datetime
    assert greeting("Sam", datetime(2026, 1, 5, 8)) == "Good morning, Sam."
    assert greeting(" ", datetime(2026, 1, 5, 14)) == "Good afternoon."
    assert greeting("Sam", datetime(2026, 1, 5, 23)) == "Good evening, Sam."
    assert greeting("Sam", datetime(2026, 1, 5, 2)) == "Good evening, Sam."


def test_home_shows_what_is_ahead_as_soon_as_it_changes(home, monkeypatch, wait_for):
    home.show()
    monkeypatch.setattr(planner, "open_tasks", lambda *_: [{"title": "Send the report"}])
    monkeypatch.setattr(planner, "upcoming", lambda *_: [])
    threading.Thread(target=home._planned.emit).start()  # the planner works on other threads
    assert wait_for(lambda: home.outlook.text() == "You have 1 open task.")


def test_nothing_is_cut_off_in_a_small_window(window, app):
    window.resize(window.minimumSize())
    app.processEvents()
    home = window._stage
    for part in (home.greeting, home.outlook, home.state, *home.ideas):
        assert part.isVisible() and home.rect().contains(part.geometry())
    for button in (window._send_btn, window._mic_btn, window._attach_btn, window._drawer_btn, window._voice_btn):
        place = button.mapTo(window, button.rect().bottomRight())
        assert window.rect().contains(place)
    home.dock()
    window._agent_controls.task_changed.emit({"words": "Typing", "step": 2, "total": 4, "paused": False})
    app.processEvents()
    assert home.stop.isVisible() and home.rect().contains(home.stop.geometry())
    assert not home.stop.geometry().intersects(home.pause.geometry())


def test_window_starts_at_home_and_the_first_word_brings_the_conversation(window, app):
    assert not window._stage.docked() and window._log.isHidden() is False and not window._log.isVisible()
    assert app.focusWidget() is window._input or window.focusWidget() is window._input
    window._log.append_log("SYS: diagnostics are not words")
    app.processEvents()
    assert not window._stage.docked()
    window._show_caption("you", "good morn")
    assert window._stage.docked() and window._log.isVisible()


def test_ideas_are_sent_or_started_for_the_user(window, app, wait_for):
    sent = []
    window.on_text_command = sent.append
    day, remind, *_ = window._stage.ideas
    remind.click()
    assert window._input.text() == "Remind me to " and not sent
    window._input.setText("")
    day.click()
    assert wait_for(lambda: sent == ["What's my day?"])
    assert window._log.messages() == [(YOU, "What's my day?", False)] and window._input.text() == ""


# ── Conversation ─────────────────────────────────────────────────────────────

def test_words_stand_on_the_line_and_stay_in_view_when_a_card_needs_room(window, app):
    window.resize(980, 700)
    for number in range(4):
        window._log.append_log(f"You: question {number}")
        window._log.append_log(f"Assistant Worker: answer {number}")
    app.processEvents()
    log = window._log
    last = log.bubbles()[-1][0]
    assert log.verticalScrollBar().maximum() == 0
    assert log.viewport().height() - last.bottom() < 60  # one answer below it
    window._show_content("Notes", "a line\n" * 40)
    app.processEvents()
    assert log.verticalScrollBar().maximum() > 0
    assert log.verticalScrollBar().value() == log.verticalScrollBar().maximum()
    log.verticalScrollBar().setValue(0)
    log.append_log("Assistant Worker: one more")
    app.processEvents()
    assert log.verticalScrollBar().value() == 0  # the reader scrolled up


def test_bubbles_keep_their_width_when_the_conversation_starts_to_scroll(window, app):
    window._log.append_log("You: hi")
    app.processEvents()
    before = window._log.viewport().width()
    for number in range(40):
        window._log.append_log(f"Assistant Worker: line {number}")
    app.processEvents()
    assert window._log.viewport().width() == before


# ── Message box ──────────────────────────────────────────────────────────────

def test_enter_sends_and_shift_enter_starts_a_line(window, wait_for):
    sent, edit = [], window._input
    window.on_text_command = sent.append
    assert not window._send_btn.isEnabled()
    press(edit, Qt.Key.Key_Return)
    edit.setText("first")
    assert window._send_btn.isEnabled()
    low = edit.height()
    press(edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier, "\r")
    edit.insertPlainText("second")
    assert edit.text() == "first\nsecond" and edit.height() > low
    press(edit, Qt.Key.Key_Return)
    assert wait_for(lambda: sent == ["first\nsecond"]) and edit.height() == low
    edit.setText("line\n" * 30)
    assert edit.height() < 7.5 * low


def drop(window, data):
    event = QDropEvent(QPointF(40, 200), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier)
    window.dropEvent(event)


def test_a_dropped_file_is_opened_and_dropped_text_is_not_sent(window, ui, tmp_path, wait_for):
    sent = []
    window.on_text_command = sent.append
    file = tmp_path / "numbers.csv"
    file.write_text("1,2")
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(file))])
    drop(window, data)
    assert wait_for(lambda: bool(sent)) and "numbers.csv" in sent[0]
    assert Path(ui.current_file) == file
    assert window._log.messages()[0][0] == NOTE and "numbers.csv" in window._log.messages()[0][1]
    words = QMimeData()
    words.setText("please check this")
    drop(window, words)
    assert window._input.text() == "please check this" and len(sent) == 1


# ── Voice states ─────────────────────────────────────────────────────────────

def test_talk_button_really_opens_and_closes_the_microphone(window, monkeypatch):
    monkeypatch.setattr(window, "_wake_state", lambda: {"ready": False, "enabled": False, "awake": True})
    window._apply_mode("CLOUD")
    window._apply_state("LISTENING")
    assert window._talk_btn.text() == "Stop"
    window._talk_btn.click()
    assert window._muted and window._talk_btn.text() == "Talk" and window._stage.state.text() == "Microphone off"
    window._talk_btn.click()
    assert not window._muted and window._assistant_state == "LISTENING"
    stopped = []
    window.on_interrupt = lambda: stopped.append(True)
    window._apply_state("SPEAKING")
    window._talk_btn.click()
    assert stopped and not window._muted


@pytest.fixture
def title_bar(monkeypatch):
    """What Windows is told about it."""
    import ctypes
    told = {}
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(
        dwmapi=SimpleNamespace(DwmSetWindowAttribute=lambda handle, what, value, size: told.update({what: value._obj.value})),
        uxtheme=SimpleNamespace(SetWindowThemeAttribute=lambda handle, kind, options, size: told.update(quiet=list(options)))),
        raising=False)
    return SimpleNamespace(told=told, colour=lambda: QColor(told[35] & 255, told[35] >> 8 & 255, told[35] >> 16).name())


def test_the_title_bar_wears_the_colours_of_the_window(window, title_bar):
    import theme
    told, colour = title_bar.told, title_bar.colour
    window.hide()
    window.show()
    assert colour() == theme.C.BG and told[20] == 1 and told["quiet"] == [3, 3]
    try:
        theme.set_theme("Light")
        assert colour() == theme.C.BG and told[20] == 0, "a new theme reaches it while the window is open"
    finally:
        theme.set_theme("Dark")
    assert told[20] == 1


@pytest.mark.parametrize("mode", ["Light", "Dark"])
def test_the_title_bar_darkens_with_the_window_under_a_question(window, title_bar, wait_for, mode):
    import theme
    try:
        theme.set_theme(mode)
        title_bar.told.clear()
        first, second = Sheet(window, "First").open(), Sheet(window, "Second").open()
        assert wait_for(lambda: first._shown == second._shown == 1)
        dark, ground = QColor(title_bar.colour()), QColor(theme.C.BG)
        assert dark.lightnessF() < ground.lightnessF() * .8
        assert title_bar.told.keys() == {35}, "only the colour, as this happens many times a second"
        second.dismiss()
        below = window.grab().toImage().pixelColor(3, window.height() - 3)
        assert title_bar.colour() == dark.name(), "the first one is still open"
        assert max(abs(a - b) for a, b in zip(below.getRgb(), dark.getRgb())) <= 2, "the same colour as right below it"
        window.hide()
        window.show()
        assert title_bar.colour() == dark.name()
        first.dismiss()
        assert title_bar.colour() == theme.C.BG
        menu = Sheet(window, "Menu", corner=(16, 60)).open()
        assert wait_for(lambda: menu._shown == 1) and title_bar.colour() == theme.C.BG, "a menu darkens nothing"
        menu.dismiss()
    finally:
        theme.set_theme("Dark")


def test_connecting_says_so_and_offers_nothing_to_stop(window):
    window._stage.dock()
    window._apply_mode("CONNECTING")
    window._apply_state("THINKING")
    assert window._stage.state.text() == "Connecting" and not window._stage.stop.isVisible()
    assert window._talk_btn.text() == "Talk"
    assert window._status["words"] == "Connecting to Gemini", "a phone has a connection of its own"
    window._apply_mode("CLOUD")
    window._apply_state("LISTENING")
    assert window._stage.state.text() == "Listening"
    window._apply_state("THINKING")
    assert window._stage.state.text() == "Thinking" and window._stage.stop.isVisible()
    window._apply_mode("RECONNECTING")
    window._apply_state("SLEEPING")
    assert window._stage.state.text() == "Reconnecting"


def test_offline_is_shown_only_when_requests_stay_here_too(window, monkeypatch):
    monkeypatch.setattr("core.providers.bridge.uses_other_provider", lambda: False)
    window._apply_mode("OFFLINE")
    assert window._connection_lbl.isVisible()
    monkeypatch.setattr("core.providers.bridge.uses_other_provider", lambda: True)
    window._apply_mode("OFFLINE")
    assert not window._connection_lbl.isVisible() and "AI provider" in window._voice_indicator_dot.text()


def test_running_task_can_be_paused_and_stopped_from_the_line(window, monkeypatch):
    controls, asked = window._agent_controls, []
    monkeypatch.setattr(controls.runtime, "control", asked.append)
    window._stage.dock()
    controls._set_task("Typing the date", 2, 4, False)
    assert window._stage.task.text() == "Step 2 of 4: Typing the date"
    window._stage.pause.click()
    controls._set_task("Typing the date", 2, 4, True)
    assert window._stage.task.text().startswith("Paused.")
    window._stage.pause.click()
    assert asked == ["pause", "continue"]
    controls._set_task(None)
    assert not window._stage.pause.isVisible()


def test_voice_sample_ends_even_though_it_plays_on_another_thread(window, monkeypatch, wait_for):
    monkeypatch.setitem(sys.modules, "core.tts", SimpleNamespace(
        EdgeTTSEngine=lambda **_: SimpleNamespace(speak=lambda words: None)))
    window._apply_state("LISTENING")
    window._on_test_voice_clicked()
    assert window._assistant_state == "SPEAKING" and not window._test_voice_btn.isEnabled()
    assert wait_for(lambda: window._assistant_state == "LISTENING") and window._test_voice_btn.isEnabled()


def test_camera_picture_is_there_exactly_while_the_camera_is_on(window, app):
    picture = QPixmap(320, 240)
    picture.fill(QColor("#336699"))
    buffer = QBuffer()
    picture.save(buffer, "JPEG")
    window._cam_stop.clear()
    window._on_cam_frame(bytes(buffer.data()))
    view = window._camera_view
    assert view.isVisible() and window._stage.rect().contains(view.geometry()) and not view.grab().isNull()
    view._off.click()
    assert window._cam_stop.is_set() and not view.isVisible()
    window._on_cam_frame(bytes(buffer.data()))  # one that was still on its way
    assert not view.isVisible()


# ── Settings and sheets ──────────────────────────────────────────────────────

@pytest.fixture
def no_autostart(monkeypatch):
    state = {"on": False}
    monkeypatch.setattr(autostart, "is_enabled", lambda: state["on"])
    monkeypatch.setattr(autostart, "set_enabled", lambda on: state.update(on=on))
    return state


def test_settings_open_change_things_and_close_with_escape(window, app, no_autostart):
    window._drawer_btn.click()
    panel = window._settings
    assert open_sheets(window.centralWidget()) == [panel]
    assert window.centralWidget().rect().contains(panel.card.geometry())
    panel.start.click()
    assert no_autostart["on"] and panel.start.isChecked()
    panel.orb.setChecked(True)
    panel.orb.click()
    assert window._agent_controls.orb_when_away is False
    stopped = []
    window.on_interrupt = lambda: stopped.append(True)
    window._escape()
    assert window._settings is None and not open_sheets(window.centralWidget()) and not stopped
    window._escape()
    assert stopped == [True]  # nothing on top any more


def test_wake_word_is_offered_only_where_it_can_work(window, monkeypatch, no_autostart):
    monkeypatch.setattr(wake_word, "is_installed", lambda: False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    window._toggle_settings()
    assert not window._settings.wake.isEnabled() and "Push to talk" in window._settings.wake.hint
    assert wake_word.install_and_download() == (False, "The installed app does not include the wake word.")
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    window._settings.refresh()
    assert window._settings.wake.isEnabled() and wake_word.WAKE_PHRASE in window._settings.wake.hint


def test_wake_phrase_is_one_the_package_has_a_model_for():
    offered = {"alexa", "hey_mycroft", "hey_jarvis", "hey_rhasspy"}
    try:
        import openwakeword
        offered = set(openwakeword.MODELS)
    except ImportError:
        pass
    assert wake_word.WAKE_MODEL in offered
    assert wake_word.WAKE_PHRASE.lower().replace(" ", "_") == wake_word.WAKE_MODEL


def test_push_to_talk_takes_the_talk_shortcut(window, monkeypatch, no_autostart):
    kept = {"on": False}
    monkeypatch.setattr("memory.config_manager.get_push_to_talk_enabled", lambda: kept["on"])
    monkeypatch.setattr("memory.config_manager.save_push_to_talk_enabled", lambda on: kept.update(on=on))
    window.on_push_to_talk = lambda on: "global"
    window._toggle_ptt()
    assert kept["on"] and not window._talk_key.isEnabled()  # held they talk; pressed they would mute
    window._toggle_ptt()
    assert not kept["on"] and window._talk_key.isEnabled()


def test_sheet_keeps_the_keyboard_and_closes_from_beside_it(window, app):
    window.activateWindow()
    window._input.setFocus()
    sheet = Sheet(window.centralWidget(), "A question")
    first, second = QLineEdit(), QLineEdit()
    sheet.body.addWidget(first)
    sheet.body.addWidget(second)
    sheet.open()
    app.processEvents()
    if app.focusWidget() is not None:  # the desktop may refuse to activate the window
        visited = []
        for _ in range(4):
            sheet.focusNextPrevChild(True)
            visited.append(app.focusWidget())
        assert visited == [first, second, sheet._cross, first]
    window.resize(700, 560)
    app.processEvents()
    assert sheet.geometry() == window.centralWidget().rect() and sheet.rect().contains(sheet.card.geometry())
    closed = []
    sheet.closed.connect(lambda: closed.append(True))
    for place, expected in ((sheet.card.geometry().center(), []), (sheet.rect().topLeft(), [True])):
        QApplication.sendEvent(sheet, QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(place), sheet.mapToGlobal(QPointF(place)), Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        assert closed == expected


def test_new_name_is_used_everywhere(window):
    window._apply_name_update("Iris", "Sam")
    assert window.windowTitle() == "Iris" and window._title_lbl.text() == "Iris"
    assert window._input.placeholderText() == "Message Iris" and "Sam" in window._stage.greeting.text()
    window._log.append_log("Iris: hello")
    assert (ASSISTANT, "hello", False) in window._log.messages()


# ── Start with the computer ──────────────────────────────────────────────────

@pytest.mark.skipif(sys.platform == "win32", reason="Windows uses a shortcut")
def test_autostart_entry_starts_the_app_and_replaces_older_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr("memory.config_manager.save_start_on_startup", lambda on: None)
    entry, old = autostart._files()
    old.parent.mkdir(parents=True)
    old.write_text("an older version")
    assert autostart.is_enabled()
    autostart.set_enabled(True)
    assert not old.exists() and "main.py" in entry.read_text(encoding="utf-8")
    autostart.set_enabled(False)
    assert not autostart.is_enabled()


def test_autostart_command_fits_the_way_the_app_runs(monkeypatch):
    assert autostart.command()[-1].endswith("main.py")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert autostart.command() == [sys.executable]


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows shortcuts")
def test_windows_shortcut_starts_the_app(tmp_path):
    pytest.importorskip("win32com.client")
    from win32com.client import Dispatch
    from core.windows_startup import make_shortcut
    path = tmp_path / "Assistant Worker.lnk"
    make_shortcut(path)
    made = Dispatch("WScript.Shell").CreateShortCut(str(path))
    assert Path(made.TargetPath).name.lower().startswith("python") and "main.py" in made.Arguments
