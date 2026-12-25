"""The floating surfaces: motion rules, command bar choices, marks and dialogs."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, QSettings, Qt
from PyQt6.QtGui import QKeyEvent, QWheelEvent
from PyQt6.QtWidgets import QApplication, QLabel, QWidget

from core.screen_context import ScreenScope
from widgets import ai_provider_dialog, command_bar, motion, privacy_dialog
from widgets.annotation_overlay import AnnotationOverlay
from widgets.ui_kit import Switch
from widgets.voice_orb import VoiceOrbWidget


@pytest.fixture
def app():
    application = QApplication.instance() or QApplication([])
    before = motion.reduced()
    motion.set_reduced(False)
    yield application
    motion.set_reduced(before)


def hidden(widget):
    """Shown as far as Qt is concerned, but never on the user's screen."""
    widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    return widget


def test_reduced_motion_applies_the_end_state_at_once(app):
    motion.set_reduced(True)
    seen, done = [], Mock()
    assert motion.animate(None, 500, seen.append, done) is None
    assert seen == [1.0]
    done.assert_called_once()


@pytest.mark.parametrize("state", ["LISTENING", "THINKING", "SPEAKING", "IDLE"])
def test_orb_timer_stops_when_hidden_or_reduced(app, state):
    orb = hidden(VoiceOrbWidget())
    orb.show()
    orb.set_state(state)
    assert orb._timer.isActive()
    orb.hide()
    assert not orb._timer.isActive()
    orb.show()
    assert orb._timer.isActive()
    orb.set_reduce_motion(True)
    assert not orb._timer.isActive()
    orb.deleteLater()


def test_orb_states_differ_even_when_still(app):
    orb = hidden(VoiceOrbWidget())
    orb.setFixedSize(80, 80)
    orb.set_reduce_motion(True)
    orb.show()
    pictures = []
    for state in ("IDLE", "LISTENING", "THINKING", "SPEAKING", "MUTED", "OFFLINE", "ERROR"):
        orb.set_state(state)
        pictures.append(orb.grab().toImage())
    assert all(a != b for i, a in enumerate(pictures) for b in pictures[i + 1:])
    orb.deleteLater()


def test_orb_reuses_its_sphere_between_frames(app):
    orb = hidden(VoiceOrbWidget())
    orb.show()
    orb.set_state("LISTENING")
    orb.grab()
    sphere = orb._sphere
    orb._tick()
    orb.grab()
    assert orb._sphere is sphere
    orb.deleteLater()


@pytest.fixture
def bar(app, monkeypatch):
    monkeypatch.setattr(command_bar, "PushToTalk",
                        lambda *a: SimpleNamespace(start=lambda: "global", stop=lambda: None))
    monkeypatch.setattr(command_bar.routines, "load", lambda: {"open reports": [1]})
    window = SimpleNamespace(on_text_command=Mock(), _log=Mock())
    widget = hidden(command_bar.CommandBar(window))
    ran = []
    monkeypatch.setattr(command_bar.threading, "Thread",
                        lambda target, args, daemon: SimpleNamespace(start=lambda: ran.append(args[0])))
    widget.ran = ran
    widget.toggle()
    widget._previous = None  # do not move the real keyboard focus
    yield widget
    widget.shutdown()
    widget.deleteLater()


def press(bar, key):
    QApplication.sendEvent(bar.input, QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


def test_enter_runs_exactly_what_was_typed(bar):
    bar.input.setText("open")
    press(bar, Qt.Key.Key_Return)
    assert bar.ran == ["open"]
    assert not bar.isVisible()


def test_suggestion_runs_only_after_it_is_chosen(bar):
    bar.input.setText("open")
    press(bar, Qt.Key.Key_Down)
    press(bar, Qt.Key.Key_Return)
    assert bar.ran == ["run routine open reports"]


def test_empty_bar_runs_nothing(bar):
    press(bar, Qt.Key.Key_Return)
    assert bar.ran == [] and bar.isVisible()


def test_closing_the_bar_stops_its_animation(bar):
    assert bar._opening is not None
    bar.dismiss()
    assert bar._opening is None


def test_mark_window_is_small_and_goes_quiet(app):
    marks = hidden(AnnotationOverlay())
    monitor = QRectF(0, 0, 1920, 1080)
    for shape in ("box", "circle", "arrow"):
        for target in (QRectF(0, 0, 40, 20), QRectF(900, 500, 80, 30), QRectF(1880, 1050, 40, 30)):
            area = marks._lay_out(target, shape, "Click Save " * 14, monitor)
            assert monitor.toRect().contains(area)
            assert area.width() * area.height() < 1920 * 1080 / 5
            marks.resize(area.size())
            marks.grab()
    marks._animation = motion.animate(marks, 5000, marks._step)
    marks.show()
    marks.timer.start(5000)
    marks.clear()
    assert marks._animation is None and not marks.timer.isActive() and not marks.isVisible()
    marks.deleteLater()


def test_provider_dialog_shows_one_provider_and_keeps_saved_keys(app, monkeypatch):
    saved = {}
    monkeypatch.setattr(ai_provider_dialog, "load_api_keys",
                        lambda: {"ai_provider": "claude", "anthropic_api_key": "stored"})
    monkeypatch.setattr(ai_provider_dialog, "save_ai_settings", saved.update)
    monkeypatch.setattr(ai_provider_dialog, "ollama_allowed", lambda url: False)
    changed = Mock()
    dialog = hidden(ai_provider_dialog.ProviderDialog(None, changed))
    dialog.show()
    assert dialog.provider() == "claude"
    assert dialog.fields["claude_model"].isVisible() and not dialog.fields["openai_model"].isVisible()
    assert dialog.fields["anthropic_api_key"].text() == ""
    dialog.rows["ollama"].setChecked(True)
    dialog.save()
    assert not saved and dialog.error.isVisible()
    dialog.rows["claude"].setChecked(True)
    dialog.save()
    assert saved["ai_provider"] == "claude" and "anthropic_api_key" not in saved
    changed.assert_called_once()
    dialog.deleteLater()


def test_stop_sharing_is_not_undone_by_apply(app, tmp_path):
    window = QWidget()
    window._voice_orb = SimpleNamespace(_reduce_motion=False)
    policy = SimpleNamespace(excluded_processes=("bank*",), excluded_windows=(), exclude_private=True)
    runtime = SimpleNamespace(
        screen=SimpleNamespace(scope=ScreenScope.WINDOW, policy=policy, clear=Mock()),
        stream=SimpleNamespace(enabled=False), set_scope=Mock(),
        executor=SimpleNamespace(adapter=SimpleNamespace(point_clicks=False, speed="Calm")))
    controls = SimpleNamespace(window=window, runtime=runtime, show_highlights=False,
                               governor=Mock(), set_reduce_motion=Mock(), frame=Mock(),
                               resource_words="Balanced, normal load")
    dialog = hidden(privacy_dialog.PrivacyDialog(
        controls, lambda: QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)))
    assert dialog.scope.currentData() == ScreenScope.WINDOW.value
    wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(dialog.scope, wheel)
    assert dialog.scope.currentData() == ScreenScope.WINDOW.value  # scrolling must not widen sharing
    assert any("Balanced, normal load" in words.text() for words in dialog.findChildren(QLabel))
    dialog.performance.setCurrentText("ECO")
    dialog.reduced.setChecked(True)
    dialog.stop_sharing()
    dialog.apply()
    assert [call.args[0] for call in runtime.set_scope.call_args_list] == [ScreenScope.OFF, ScreenScope.OFF.value]
    controls.set_reduce_motion.assert_called_once_with(True)
    controls.governor.set_mode.assert_called_once_with("ECO")
    assert policy.excluded_processes == ("bank*",)
    assert runtime.executor.adapter.speed == "Calm"
    window.deleteLater()


def test_switch_works_from_the_keyboard_and_settles_when_hidden(app):
    switch = hidden(Switch("Reduce motion", "Still pictures"))
    switch.show()
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(switch, QKeyEvent(kind, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
    assert switch.isChecked()
    switch.hide()
    assert switch._animation is None and switch._knob == 1.0
    switch.deleteLater()


def test_monitor_is_matched_by_position_not_by_name(app, monkeypatch):
    from PyQt6.QtCore import QRect
    from widgets import screens

    def screen(name, area, ratio):
        return SimpleNamespace(name=lambda: name, geometry=lambda: area, devicePixelRatio=lambda: ratio)
    laptop = screen("LEN140WUXGA", QRect(0, 0, 1280, 800), 1.5)
    second = screen("DELL", QRect(1920, 0, 1920, 1080), 1.0)
    monkeypatch.setattr(screens.QApplication, "screens", staticmethod(lambda: [laptop, second]))

    def info(*area):
        return {"Monitor": area, "Device": "display"}
    assert screens.screen_for(info(0, 0, 1920, 1200)) is laptop
    assert screens.screen_for(info(1920, 0, 3840, 1080)) is second
    assert screens.screen_for(info(-1920, 0, 0, 1080)) is None  # never guess a monitor


@pytest.mark.skipif(__import__("os").name != "nt", reason="uses Windows monitor data")
def test_mark_lands_on_its_target(app):
    motion.set_reduced(True)
    marks = hidden(AnnotationOverlay())
    marks.annotate((200, 300, 420, 340), "box", "Click Save", seconds=60)
    ratio = marks.screen().devicePixelRatio()
    assert marks.isVisible()
    assert marks.geometry().contains(round(310 / ratio), round(320 / ratio))
    assert marks._animation is None  # reduced motion: straight to the resting mark
    marks.clear()
    marks.deleteLater()
