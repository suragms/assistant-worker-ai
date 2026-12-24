"""The live interface: words as they are spoken, the lit line, the floating bar, the home screen."""
import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSettings, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPainter
from PyQt6.QtWidgets import QApplication

from core.screen_context import ScreenScope
from widgets import horizon, icons, motion
from widgets.conversation_log import ASSISTANT, NOTE, YOU, LogWidget
from widgets.horizon import Horizon
from widgets.live_bar import LiveBar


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


# ── Conversation ─────────────────────────────────────────────────────────────

@pytest.fixture
def log(app):
    widget = hidden(LogWidget())
    widget.resize(600, 300)
    widget.show()
    yield widget
    widget.deleteLater()


def test_words_grow_in_place_and_the_final_line_replaces_them(log):
    log.set_live(YOU, "open")
    log.set_live(YOU, "open the")
    log.set_live(ASSISTANT, "Opening")
    assert log.messages() == [(YOU, "open the", True), (ASSISTANT, "Opening", True)]
    log.append_log("You: open the report")
    log.append_log("Assistant Worker: Opening it now.")
    assert log.messages() == [(YOU, "open the report", False), (ASSISTANT, "Opening it now.", False)]


def test_words_that_arrive_late_go_above_the_answer(log):
    log.set_live(ASSISTANT, "It is sunny.")
    log.set_live(YOU, "what is the weather")
    assert [kind for kind, _, _ in log.messages()] == [YOU, ASSISTANT]
    log.append_log("You: what is the weather")
    log.append_log("Assistant Worker: It is sunny.")
    log.set_live(ASSISTANT, "Anything else?")
    log.append_log("You: no thanks")  # never seen live
    assert [text for _, text, _ in log.messages()][-2:] == ["no thanks", "Anything else?"]


def test_a_repeated_answer_can_be_dropped(log):
    log.append_log("Assistant Worker: Done.")
    log.set_live(ASSISTANT, "Done.")
    log.set_live(ASSISTANT, "")
    assert log.messages() == [(ASSISTANT, "Done.", False)]


def test_a_typed_message_does_not_replace_spoken_words(log):
    log.set_live(YOU, "could you")
    log.add(YOU, "typed instead")
    assert log.messages() == [(YOU, "could you", True), (YOU, "typed instead", False)]


def test_diagnostics_and_problems_are_told_apart(log):
    log.append_log("SYS: Reconnected")
    log.append_log("[internal]")
    log.append_log("ERR: Shortcut failed")
    log.append_log("Assistant Worker: First line\nsecond line")
    assert list(log.diagnostics) == ["SYS: Reconnected", "[internal]"]
    assert log.messages() == [(NOTE, "Shortcut failed", False), (ASSISTANT, "First line\nsecond line", False)]


def test_new_words_do_not_pull_the_reader_down(log):
    for number in range(40):
        log.append_log(f"Assistant Worker: line {number}")
    bar = log.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == bar.maximum()
    bar.setValue(0)
    log.set_live(ASSISTANT, "still talking")
    assert bar.value() == 0


def test_bubbles_stay_inside_the_window(log):
    log.append_log("You: " + "a rather long question about the quarterly report " * 6)
    log.append_log("You: hi")
    QApplication.processEvents()
    for width in (300, 900, 1500):
        log.resize(width, 400)
        QApplication.processEvents()
        area = log.viewport().rect()
        wide, small = [bubble for bubble, _ in log.bubbles()]
        assert wide.left() >= 0 and wide.right() <= area.right() + 1
        assert abs(wide.right() - small.right()) < 2 and small.width() < 80
        assert not log.grab().isNull()


# ── Words from the voice session ─────────────────────────────────────────────

def test_voice_loop_shows_words_as_they_are_spoken(monkeypatch):
    pytest.importorskip("sounddevice")
    from main import AssistantWorkerLive
    shown, logged = [], []
    app = object.__new__(AssistantWorkerLive)
    app.__dict__.update(
        _withdrawn_calls=set(), _interrupted=False, _turn_done_event=None, _last_user_speech=0.0,
        _last_out_logged="", _session_log=[], _dashboard=None, _vision_close_pending=False, _asst_name="Assistant Worker",
        audio_in_queue=asyncio.Queue(), _out_stream=None, _play_cursor=0.0, _visemes=SimpleNamespace(feed_text=lambda text: None, reset=lambda: None),
        ui=SimpleNamespace(set_caption=lambda *line: shown.append(line), write_log=logged.append,
                           set_transcript=lambda text: None))
    app._agent_control_command = lambda text: False
    app._compact_session_history = lambda: None

    def content(said="", heard="", done=False, cut=False):
        return SimpleNamespace(session_resumption_update=None, data=None, tool_call=None, tool_call_cancellation=None,
                               server_content=SimpleNamespace(
                                   output_transcription=SimpleNamespace(text=said) if said else None,
                                   input_transcription=SimpleNamespace(text=heard) if heard else None,
                                   turn_complete=done, interrupted=cut))

    class Session:
        async def receive(self):
            yield content(heard="what time")
            yield content(heard="is it")
            yield content(said="It is")
            yield content(said="nine.")
            yield content(done=True)
            app.audio_in_queue.put_nowait(b"left over")
            yield content(said="Shall I")
            yield content(cut=True)
            assert app.audio_in_queue.empty()  # the server says the user cut in: stop at once
            yield content(done=True)
            yield content(said="First half")
            app._interrupted = True  # the user pressed Stop
            yield content(said="that nobody hears")
            yield content(done=True)
            raise EOFError

    async def run():
        app.session = Session()
        with pytest.raises(EOFError):
            await app._receive_audio()
    asyncio.run(asyncio.wait_for(run(), 5))
    assert shown == [("you", "what time"), ("you", "what time is it"), ("assistant", "It is"),
                     ("assistant", "It is nine."), ("assistant", ""), ("assistant", "Shall I"), ("assistant", ""),
                     ("assistant", "First half"), ("assistant", "")]
    assert logged == ["You: what time is it", "Assistant Worker: It is nine.", "Assistant Worker: Shall I",
                      "Assistant Worker: First half…"]


# ── The lit line ─────────────────────────────────────────────────────────────

@pytest.fixture
def line(app):
    widget = hidden(Horizon())
    widget.resize(640, 80)
    widget.set_layout(60, 0)
    widget.show()
    yield widget
    widget.deleteLater()


def loudest(line):
    """Distance from the orb at which the line is tallest."""
    heights = [(abs(line.sound_at(distance)), distance) for distance in range(0, 540, 10)]
    return max(heights)[1]


@pytest.mark.parametrize("state, inward", [("LISTENING", True), ("SPEAKING", False)])
def test_sound_travels_towards_whoever_takes_it_in(line, state, inward):
    line.set_state(state)
    line.set_audio_level(.9)
    for _ in range(4):
        line.advance(.02)
    line.set_audio_level(0)
    for _ in range(4):
        line.advance(.02)
    early = loudest(line)
    for _ in range(20):
        line.advance(.02)
    late = loudest(line)
    assert late < early - 100 if inward else late > early + 100


def test_a_short_line_shows_the_voice_at_once(line):
    line.resize(260, 56)
    line.set_layout(50, 0)
    line.set_state("LISTENING")
    line.set_audio_level(.9)
    for _ in range(5):
        line.advance(.02)
    assert max(line.sound_at(distance) for distance in range(0, 210, 10)) > .2


def test_a_new_speaker_starts_with_an_empty_line(line):
    line.set_state("LISTENING")
    line.set_audio_level(1)
    for _ in range(50):
        line.advance(.02)
    assert line.sound_at(100) > .3
    line.set_state("SPEAKING")
    assert line.sound_at(100) == 0


def test_line_says_the_state_without_moving(line):
    line.set_reduce_motion(True)
    pictures = []
    for state in ("IDLE", "LISTENING", "THINKING", "ACTING", "SPEAKING", "MUTED", "OFFLINE", "ERROR"):
        line.set_state(state)
        pictures.append(line.grab(QRect(70, 0, 570, 80)).toImage())  # without the orb
    line.set_state("ACTING")
    for step in (1, 2):
        line.set_progress(step, 4)
        pictures.append(line.grab(QRect(70, 0, 570, 80)).toImage())
    assert line.accessibleDescription() == "Working, step 2 of 4"
    line.set_held(True)
    pictures.append(line.grab(QRect(70, 0, 570, 80)).toImage())
    assert all(a != b for i, a in enumerate(pictures) for b in pictures[i + 1:])


def test_progress_survives_a_remark_and_ends_with_the_task(line):
    line.set_state("ACTING")
    line.set_progress(3, 4)
    line.set_state("SPEAKING")
    line.set_state("ACTING")
    assert line.progress() == (3, 4)
    line.set_progress(0, 0)
    assert line.progress() == (0, 0) and "step" not in line.accessibleDescription()


def test_a_paused_task_stands_still(line):
    line.set_state("ACTING")
    assert line._timer.isActive()
    line.set_held(True)
    assert not line._timer.isActive()
    line.set_held(False)
    assert line._timer.isActive()


def test_listening_to_silence_uses_the_low_frame_rate(line):
    line.set_state("LISTENING")
    for _ in range(80):
        line.advance(.02)
    slow = line._timer.interval()
    line.set_audio_level(.8)
    line.advance(.02)
    assert line._timer.interval() < slow


def test_line_rests_when_it_cannot_be_seen(line):
    line.set_state("SPEAKING")
    assert line._timer.isActive()
    line.hide()
    assert not line._timer.isActive()


def test_line_follows_the_assistants_own_voice(line, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(horizon.time, "time", lambda: now[0])
    line.set_state("SPEAKING")
    line.push_visemes([(.8, .5, .5)] * 5, .02, 100.5)  # sounds half a second from now
    line.advance(.02)
    assert line._target_level == 0
    now[0] = 100.55
    line.advance(.02)
    assert line._target_level > .5
    now[0] = 101.5  # the sentence is over
    line.advance(.02)
    assert line._target_level == 0


# ── Icon buttons ─────────────────────────────────────────────────────────────

def test_every_icon_draws_something(app):
    pictures = {}
    for name in icons.NAMES:
        picture = QImage(48, 48, QImage.Format.Format_ARGB32_Premultiplied)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        icons.draw(painter, name, QRectF(0, 0, 48, 48), QColor("white"))
        painter.end()
        assert any(picture.pixelColor(x, y).alpha() for x in range(0, 48, 2) for y in range(0, 48, 2)), name
        pictures[name] = picture
    names = list(pictures)
    assert all(pictures[a] != pictures[b] for i, a in enumerate(names) for b in names[i + 1:])


def test_icon_button_has_a_name_and_works_from_the_keyboard(app):
    pressed = []
    button = hidden(icons.IconButton("mic", "Turn microphone off", lambda: pressed.append(1)))
    button.show()
    assert button.accessibleName() == button.toolTip() == "Turn microphone off"
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(button, QKeyEvent(kind, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
    assert pressed == [1]
    button.show_as("mic_off", "Turn microphone on")
    assert button.accessibleName() == "Turn microphone on"
    button.set_presence(0)  # not there yet during an opening: it must not take a click
    button.click()
    assert pressed == [1]
    button.deleteLater()


# ── The live bar ─────────────────────────────────────────────────────────────

@pytest.fixture
def stored(tmp_path):
    """Preferences in a file of their own, never the user's."""
    return lambda *_: QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def bar(app, stored):
    calls = []

    def note(name):
        return lambda *args: calls.append((name, *args))
    motion.set_reduced(True)  # end states at once; the opening has its own test
    controller = SimpleNamespace(
        window=SimpleNamespace(_toggle_mute=note("microphone")), toggle_live=note("live"), type_here=note("type"),
        stop=note("stop"), open_window=note("open"),
        runtime=SimpleNamespace(set_scope=note("scope"), control=note("control")))
    widget = hidden(LiveBar(controller, stored))
    widget.calls = calls
    yield widget
    widget.hide()
    widget.deleteLater()


def words(bar):
    return bar.words.text()


def lower_edge(bar):
    return bar.geometry().bottom()


def test_bar_says_what_matters_most(bar):
    bar.show_state("LISTENING")
    assert words(bar) == "Listening"
    bar.caption("you", "open the report")
    assert words(bar) == "“open the report”"
    bar.show_state("THINKING")  # the user's turn has been taken
    assert words(bar) == "Thinking"
    bar.caption("assistant", "Opening it.")
    assert words(bar) == "Opening it."
    bar.show_task("Open the report", 2, 4)
    assert words(bar) == "Step 2 of 4: Open the report"
    assert bar.orb.progress() == (2, 4)
    bar.show_state("SPEAKING")  # what it says now matters more than the step it is on
    assert words(bar) == "Opening it."
    bar.ask("Delete file", "Target: report.docx")
    assert words(bar) == "Allow this?\nDelete file\nTarget: report.docx"
    bar.end_question()
    bar.show_state("ACTING")
    bar.show_task("Open the report", 2, 4, paused=True)
    assert words(bar) == "Paused. Step 2 of 4: Open the report" and bar.pause.accessibleName() == "Continue"
    bar.show_task("")
    bar.show_state("ERROR", "The window was closed.")
    assert words(bar) == "The window was closed."


def test_long_captions_keep_three_lines_and_the_newest_words(bar):
    bar.reveal()
    bar.caption("assistant", "Short.")
    low, bottom = bar.height(), lower_edge(bar)
    speech = " ".join(f"word{number}" for number in range(120))
    bar.caption("assistant", speech)
    lines = bar.words._lines(bar.words.width())
    assert len(lines) == 3 and lines[-1][1] > 3
    assert speech[-1] == "9" and bar.height() > low
    assert lower_edge(bar) == bottom  # it grows upwards
    bar._forget_words()
    assert words(bar) == "Ready" and bar.height() == low


def test_question_on_the_bar_shows_its_beginning_and_takes_the_answer(bar):
    answers = []
    bar.answered.connect(answers.append)
    bar.ask("Send message", "To: Anna\n" + "very long text " * 60)
    assert bar.isVisible() and bar.reasons() == {"question"}
    assert words(bar).startswith("Allow this?\nSend message\nTo: Anna\nvery long text")
    assert words(bar).endswith("Open the main window to read all of it.")
    assert bar.allow.isVisible() and bar.cancel.isVisible()
    screen = bar.screen().availableGeometry()
    assert screen.contains(bar.geometry().adjusted(10, 10, -10, -10))
    bar.cancel.click()
    bar.allow.click()
    assert answers == [False, True]
    bar.end_question()
    assert not bar.isVisible() and not bar.allow.isVisibleTo(bar)


def test_bar_shrinks_to_the_orb_and_opens_again(bar):
    bar.reveal()
    bottom, orb = lower_edge(bar), None
    bar.collapse()
    assert bar.small and bar.width() < 100 and lower_edge(bar) == bottom
    assert not bar.mic.isVisible() and not bar.words.isVisible()
    centre = bar.geometry().center().x()
    bar.show_state("SPEAKING")  # a stop button joins the orb, which stays where it is
    assert bar.stop.isVisible() and bar.width() > 100
    orb = bar.orb.mapToGlobal(bar.orb.orb_rect().center().toPoint()).x()
    assert abs(orb - centre) <= 1
    bar.stop.click()
    assert bar.calls == [("stop",)]
    bar.collapse()
    assert bar.mic.isVisible() and bar.words.isVisible() and lower_edge(bar) == bottom


def test_a_question_opens_the_orb_and_gives_the_place_back(bar):
    bar.reveal("away", small=True)
    assert bar.small
    bar.ask("Delete file", "")
    assert not bar.small and bar.allow.isVisible()
    bar.end_question()
    assert bar.isVisible() and bar.small
    bar.collapse()  # opened by the user, so it stays open
    bar.ask("Delete file", "")
    bar.end_question()
    assert bar.isVisible() and not bar.small
    bar.leave("away")
    assert not bar.isVisible()


def test_visit_leaves_by_itself_but_not_in_the_middle_of_something(bar):
    bar.reveal("visit")
    bar.show_state("SPEAKING")
    bar._visit_over()
    assert bar.isVisible()
    bar.show_state("LISTENING")
    bar._visit_over()
    assert not bar.isVisible()
    bar.reveal("visit")
    bar.reveal("sharing")
    bar._visit_over()
    assert bar.isVisible() and bar.reasons() == {"sharing"}


def test_bar_remembers_its_place_and_stays_on_the_screen(bar, stored):
    def drag(start, end):
        for kind, at in ((QEvent.Type.MouseButtonPress, start), (QEvent.Type.MouseMove, end),
                         (QEvent.Type.MouseButtonRelease, end)):
            button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
            held = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
            place = QPointF(at)
            QApplication.sendEvent(bar, QMouseEvent(
                kind, QPointF(bar.mapFromGlobal(at)), place, button, held, Qt.KeyboardModifier.NoModifier))
    bar.reveal()
    start = bar.geometry().center()
    drag(start, start - QPoint(60, 200))
    moved = bar.geometry()
    assert moved.center() == start - QPoint(60, 200)
    bar.hide()
    bar.reveal()
    assert bar.geometry() == moved
    drag(moved.center(), QPoint(-300, 5000))  # far outside
    screen = bar.screen().availableGeometry()
    assert screen.contains(bar.geometry().adjusted(10, 10, -10, -10))


def test_hiding_the_bar_stops_sharing(bar):
    bar.show_sharing("WINDOW CONTEXT", "Sees Notepad", live=True)
    bar.reveal("sharing")
    assert bar.sharing.isVisible() and bar.sharing.text() == "Sees Notepad"
    assert bar.leave_button.accessibleName() == "Hide and stop sharing"
    bar.leave_button.click()
    assert not bar.isVisible() and bar.calls == [("scope", ScreenScope.OFF)]


def test_bar_opens_out_of_the_orb_and_folds_back(bar, app):
    motion.set_reduced(False)
    bar.reveal()
    assert bar._arrived == 0 and bar._open == 0 and not bar.mic.isVisible()
    middle = bar.orb.mapToGlobal(bar.orb.orb_rect().center().toPoint())
    assert abs(middle.x() - bar.geometry().center().x()) <= 1  # it starts as an orb in the middle
    deadline = time.monotonic() + 3
    while bar._open < 1 and time.monotonic() < deadline:
        app.processEvents()
    assert bar._open == 1 and bar.mic.isVisible()
    assert bar.orb.orb_rect().left() < 30  # it rolled to the left and drew the line behind it
    bar.leave("user")
    assert bar.isVisible()
    while bar.isVisible() and time.monotonic() < deadline:
        app.processEvents()
    assert not bar.isVisible()


# ── The main window ──────────────────────────────────────────────────────────

@pytest.fixture
def ui(app, stored, monkeypatch):
    from core.paths import FACE_MODEL_PATH
    from ui import AssistantWorkerUI
    monkeypatch.setattr("widgets.agent_controls.QSettings", stored)
    shown = AssistantWorkerUI(str(FACE_MODEL_PATH))
    shown._win._ready = True
    motion.set_reduced(True)
    yield shown
    shown._win._agent_controls.shutdown()
    shown._win._tray.hide()
    shown._win._is_quitting = True
    shown._win.close()
    shown._win.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_orb_stays_only_while_the_assistant_can_hear_or_see(ui, app):
    window, floating = ui._win, ui._win._agent_controls.floating
    window._apply_state("LISTENING")
    assert not floating.isVisible()
    window.showMinimized()
    app.processEvents()
    assert floating.isVisible() and floating.small
    window._toggle_mute()
    assert not floating.isVisible()
    window._toggle_mute()
    assert floating.isVisible()
    window._apply_state("SLEEPING")
    assert not floating.isVisible()
    window._apply_state("LISTENING")
    window._restore_from_tray()
    app.processEvents()
    assert not floating.isVisible()
    window._agent_controls.orb_when_away = False
    window.showMinimized()
    app.processEvents()
    assert not floating.isVisible()


def test_plan_is_told_step_by_step_until_it_is_over(ui, app):
    window, controls = ui._win, ui._win._agent_controls
    tasks = []
    controls.task_changed.connect(tasks.append)
    window._apply_state("LISTENING")
    controls.receive({"step": 1, "total": 2, "reason": "Open Notepad"})
    controls.receive({"state": "Observing", "action": "OpenApplication", "reason": "Open Notepad"})
    controls.receive({"state": "Acting", "action": "OpenApplication", "reason": "Open Notepad"})
    assert words(controls.floating) == "Step 1 of 2: Open Notepad" and window._assistant_state == "ACTING"
    assert controls.floating.orb.progress() == (1, 2)
    controls.receive({"state": "completed", "action": "OpenApplication", "message": ""})
    controls.receive({"step": 2, "total": 2, "reason": "Write the date"})
    assert words(controls.floating) == "Step 2 of 2: Write the date"
    controls.receive({"plan": "completed"})
    assert words(controls.floating) == "Listening" and window._assistant_state == "LISTENING"
    assert tasks[-1] is None and controls.floating.orb.progress() == (0, 0)
    controls.receive({"state": "Acting", "action": "MoveFile", "reason": ""})
    assert words(controls.floating) == "Move file"
    controls.receive({"state": "failed", "action": "MoveFile", "message": "The file is open in Word."})
    assert words(controls.floating) == "The file is open in Word." and window._assistant_state == "ERROR"
    controls._rest()
    assert window._assistant_state == "LISTENING"


def test_question_is_asked_once_and_a_no_ends_the_task(ui, monkeypatch):
    from core import confirm
    window, controls, done = ui._win, ui._win._agent_controls, []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", lambda title, detail: window._show_confirm_banner(title, detail))
    monkeypatch.setattr(confirm, "_hide_cb", None)
    window.showMinimized()
    controls.receive({"step": 1, "total": 1, "reason": "Delete the old report"})
    confirm.request("key", "Delete file", "Target: report.docx", lambda: done.append(True))
    assert controls.floating.allow.isVisible() and window._confirm_overlay is not None
    controls.floating.cancel.click()
    assert window._confirm_overlay is None and not controls.floating.allow.isVisible()
    assert not confirm.pending_title() and not done
    assert "Delete" not in words(controls.floating)
    confirm.request("key", "Delete file", "Target: report.docx", lambda: done.append(True))
    window._confirm_expired()
    assert not confirm.pending_title() and not done and window._confirm_overlay is None
    assert window._log.messages()[-1][0] == NOTE


def test_muted_microphone_stays_visible_after_an_answer(ui):
    window = ui._win
    window._toggle_mute()
    window._apply_state("SPEAKING")
    window._apply_state("LISTENING")  # what the voice engine reports after every answer
    assert window._assistant_state == "MUTED"
    window._toggle_mute()
    assert window._assistant_state == "LISTENING"


def test_captions_reach_the_conversation_and_the_bar(ui, app):
    window = ui._win
    ui.set_caption("you", "what time")
    app.processEvents()
    assert words(window._agent_controls.floating) == "“what time”"
    window._input.setText("and the date?")
    window._send()  # typing does not end what is being said
    assert (YOU, "what time", True) in window._log.messages()
    ui.write_log("Assistant Worker: It is nine.")  # a provider without live words
    app.processEvents()
    assert words(window._agent_controls.floating) == "It is nine."


def test_sound_from_the_audio_thread_reaches_every_line(ui, app):
    window = ui._win
    orbs = window._voice_orb, window._agent_controls.floating.orb
    speaker = threading.Thread(target=ui.set_audio_level, args=(.5,))
    speaker.start()
    speaker.join()
    app.processEvents()
    assert all(orb._target_level > .4 for orb in orbs)
    assert window._mic_level_bar.value() == 50
    window._apply_state("SPEAKING")
    ui.push_visemes([(.9, .5, .5)] * 3, .02, time.time() - .01)
    for orb in orbs:
        orb.advance(.02)
        assert orb._target_level > .8
