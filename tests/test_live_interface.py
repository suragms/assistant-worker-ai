"""The live interface: words as they are spoken, the lit line, the floating bar, the home screen."""
import asyncio
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QEvent, QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QPainter
from PyQt6.QtWidgets import QApplication

from widgets import icons, motion
from widgets.conversation_log import ASSISTANT, NOTE, YOU, LogWidget
from widgets.horizon import Horizon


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
    assert all(a != b for i, a in enumerate(pictures) for b in pictures[i + 1:])


def test_progress_ends_with_the_task(line):
    line.set_state("ACTING")
    line.set_progress(3, 4)
    line.set_state("THINKING")  # between two steps
    assert line.progress() == (3, 4)
    line.set_state("SPEAKING")
    assert line.progress() == (0, 0)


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
