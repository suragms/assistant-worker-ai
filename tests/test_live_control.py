"""Live control: steering a running task, pointer pacing, drawing on screen, one-button sharing."""
import asyncio
import json
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from core import confirm, pointer
from core.agent_runtime import AgentRuntime, DesktopAdapter
from core.live_speech import LiveSpeech
from core.providers.base import Reply, ToolCall
from core.providers.chat_agent import ChatAgent
from core.screen_context import Element, ScreenContext, ScreenScope


class Provider:
    def __init__(self):
        self.performed, self.during = [], lambda: None
        self.names = ["One", "Two", "Three"]

    def observe(self, *args, **kwargs):
        return ScreenContext(window_handle=7, active_window_title="Example", cursor_position=(0, 0), visible_elements=[
            Element(str(i), name, "ListItem", (i * 100, 0, i * 100 + 50, 40), selected=name in self.performed)
            for i, name in enumerate(self.names)])

    def perform(self, action, context, element):
        self.performed.append(action.target_str)
        self.during()


@pytest.fixture
def runtime(monkeypatch):
    monkeypatch.setattr(confirm, "request", lambda *args: "Pending")
    value = AgentRuntime()
    value.screen.provider = Provider()
    value.screen.set_scope(ScreenScope.WINDOW)
    value.events = []
    value.listeners.append(value.events.append)
    value.executor.adapter.speed = "Instant"
    return value


PLAN = [{"type": "SelectItem", "target": name} for name in ("One", "Two", "Three")]


def test_a_correction_ends_the_plan_after_the_current_step(runtime):
    runtime.screen.provider.during = lambda: runtime.steer("no, use the other list")
    result = json.loads(runtime.run_plan(PLAN))
    assert result["status"] == "redirected" and result["completed_steps"] == 1
    assert runtime.screen.provider.performed == ["One"]
    runtime.screen.provider.during = lambda: None
    assert json.loads(runtime.run(PLAN[2]))["status"] == "completed"  # no new permission needed


def test_acknowledging_does_not_interrupt(runtime):
    runtime.screen.provider.during = lambda: runtime.steer("Okay")
    assert json.loads(runtime.run_plan(PLAN))["status"] == "completed"
    assert runtime.steer("open mail") is False  # nothing is running


def test_stop_wins_over_a_correction(runtime):
    def both():
        runtime.steer("use the other list")
        runtime.control("stop")
    runtime.screen.provider.during = both
    assert json.loads(runtime.run_plan(PLAN))["status"] == "stopped"
    runtime.screen.provider.during = lambda: None
    assert json.loads(runtime.run(PLAN[1]))["status"] == "stopped"


def test_correcting_a_paused_task_drops_the_waiting_step(runtime):
    runtime.executor.adapter.speed = "Calm"
    runtime.emit = lambda event, emit=runtime.emit: (emit(event), "pointer" in event and runtime.control("pause"))
    done = []
    worker = threading.Thread(target=lambda: done.append(json.loads(runtime.run_plan(PLAN))))
    worker.start()
    deadline = time.monotonic() + 3
    while runtime.executor.control.resumed.is_set() and time.monotonic() < deadline:
        time.sleep(.01)
    assert runtime.steer("not that one")
    worker.join(5)
    assert done[0]["status"] == "redirected" and runtime.screen.provider.performed == []


def test_stop_reaches_the_pointer_on_its_way(runtime):
    runtime.executor.adapter.speed = "Calm"
    runtime.emit = lambda event, emit=runtime.emit: (emit(event), "pointer" in event and runtime.control("stop"))
    started = time.monotonic()
    assert json.loads(runtime.run(PLAN[2]))["status"] == "stopped"
    assert time.monotonic() - started < .2 and runtime.screen.provider.performed == []


def test_pointer_time_grows_with_distance_and_setting():
    near, far = pointer.seconds((0, 0), (200, 0), "Calm"), pointer.seconds((0, 0), (800, 0), "Calm")
    assert 0 < near < far <= 1.2
    assert pointer.seconds((0, 0), (800, 0), "Fast") < far
    assert pointer.seconds((0, 0), (800, 0), "Instant") == 0


# ── Drawing ──────────────────────────────────────────────────────────────────

@pytest.fixture
def drawing(runtime, monkeypatch):
    monkeypatch.setattr(DesktopAdapter, "window_point", staticmethod(
        lambda x, y, handle: (int(x), int(y)) if 0 <= x <= 1000 and 0 <= y <= 1000 else (_ for _ in ()).throw(ValueError("range"))))
    return runtime


def test_marks_use_controls_and_positions(drawing):
    reply = drawing.draw([{"shape": "circle", "target": "Two", "caption": "1. This"},
                          {"shape": "text", "x": 100, "y": 200, "caption": "Note"},
                          {"shape": "draw", "points": [{"x": 5, "y": 9}, {"x": 50, "y": 2}, {"x": 90, "y": 40}]}], 500)
    event = drawing.events[-1]
    assert "3 marks" in reply and event["seconds"] == 120 and event["window"] == 7
    assert event["marks"][0]["bounds"] == (100, 0, 150, 40)
    assert event["marks"][2]["bounds"] == (5, 2, 91, 41)
    assert drawing.screen.provider.performed == []
    drawing.local_text("clear the drawings")
    assert drawing.events[-1] == {"marks": []}


@pytest.mark.parametrize("marks", [
    [], [{"shape": "box", "target": "One"}] * 9, [{"shape": "star", "target": "One"}], [{"shape": "text", "x": 1, "y": 1}],
    [{"shape": "draw", "points": [{"x": 1, "y": 1}]}], [{"shape": "box", "target": "One"}, {"shape": "box", "target": "Gone"}],
    [{"shape": "box", "x": 50, "y": 50, "x2": 10, "y2": 60}], [{"shape": "box", "x": 5000, "y": 1}], ["box"]])
def test_bad_marks_draw_nothing(drawing, marks):
    before = len(drawing.events)
    with pytest.raises((ValueError, TypeError)):
        drawing.draw(marks)
    assert len(drawing.events) == before


def test_no_drawing_without_sharing(drawing):
    drawing.set_scope(ScreenScope.OFF)
    assert "Enable sharing" in drawing.draw([{"shape": "box", "x": 1, "y": 1}])


# ── Hearing the user during a task ───────────────────────────────────────────

def test_late_words_of_the_request_are_not_a_correction():
    now = [0.0]
    speech = LiveSpeech(lambda: now[0])
    assert speech.add("open") is True
    speech.tool_started()
    now[0] = .8
    assert speech.add("notepad") is False and not speech.is_correction
    now[0] = 4
    assert speech.add("stop") is True and speech.text == "stop" and speech.is_correction


def test_voice_loop_hears_stop_while_a_tool_runs(monkeypatch):
    pytest.importorskip("sounddevice")
    from main import AssistantWorkerLive
    app = object.__new__(AssistantWorkerLive)
    app.__dict__.update(_withdrawn_calls=set(), _interrupted=False, _turn_done_event=None, _pending_vision=None,
                        _last_user_speech=0.0)
    order, release = [], None

    async def slow_tool(fc):
        order.append("tool started")
        await release.wait()
        order.append("tool ended")
        return SimpleNamespace(id=fc.id)

    def command(text):
        order.append(text)
        if text == "stop":
            release.set()
            return True
        return False
    app._execute_tool, app._agent_control_command = slow_tool, command

    def message(**fields):
        return SimpleNamespace(**{**dict(session_resumption_update=None, data=None, server_content=None, tool_call=None,
                                         tool_call_cancellation=None), **fields})
    sent = []

    class Session:
        async def receive(self):
            yield message(tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id="a", name="desktop_agent"),
                                                                    ]))
            await asyncio.sleep(.02)
            yield message(server_content=SimpleNamespace(output_transcription=None, turn_complete=False,
                                                         input_transcription=SimpleNamespace(text="stop")))
            await asyncio.sleep(.05)
            yield message(tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id="b", name="x")]),
                          tool_call_cancellation=SimpleNamespace(ids=["b"]))
            await asyncio.sleep(.05)
            raise EOFError

        async def send_tool_response(self, function_responses):
            sent.append([r.id for r in function_responses])

    async def main():
        nonlocal release
        release = asyncio.Event()
        app.session = Session()
        with pytest.raises(EOFError):
            await app._receive_audio()
    asyncio.run(asyncio.wait_for(main(), 5))
    assert order == ["tool started", "stop", "tool ended"]
    assert sent == [["a"]]  # the withdrawn call is neither run nor answered


def test_typed_correction_reaches_the_next_answer(tmp_path, monkeypatch):
    from core.providers import history
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "history.json")
    ran, seen = [], []

    class Fake:
        model = "m"
        replies = [Reply("", [ToolCall("1", "t", {}), ToolCall("2", "t", {})]), Reply("Done with blue.", [])]

        def complete(self, system, messages, tools):
            return self.replies.pop(0)

        def user_message(self, text, image):
            return {"role": "user", "content": text}

        def add_results(self, messages, results):
            seen.extend(output for _call, output, _failed in results)

    async def run(call):
        ran.append(call.id)
        agent.steer("use the blue one")
        return "ok", False
    agent = ChatAgent(run)
    assert asyncio.run(agent.ask(Fake(), "pick one", [{"name": "t"}])) == "Done with blue."
    assert ran == ["1"] and "use the blue one" in seen[-1] and agent.take_notes() == ""


# ── On screen ────────────────────────────────────────────────────────────────

@pytest.fixture
def desktop(monkeypatch):
    """One unscaled monitor and one window, as Windows would describe them."""
    from PyQt6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication(sys.argv)
    area = app.primaryScreen().geometry()
    ratio = app.primaryScreen().devicePixelRatio()
    state = SimpleNamespace(app=app, rect=(0, 0, 500, 500), front=7, owner=1)
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(
        MonitorFromRect=lambda rect: 1, GetMonitorInfo=lambda handle: {
            "Monitor": (area.left(), area.top(), area.left() + int(area.width() * ratio),
                        area.top() + int(area.height() * ratio)), "Device": "d"}))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        IsWindow=lambda h: True, IsIconic=lambda h: False, GetForegroundWindow=lambda: state.front,
        GetWindowRect=lambda h: state.rect))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda h: (0, state.owner)))
    state.window = QWidget()
    yield state
    state.window.deleteLater()


MARKS = [{"bounds": (100, 100, 180, 130), "shape": "box", "caption": "1. Open this"},
         {"bounds": (110, 135, 190, 165), "shape": "underline", "caption": "2. Then this"},
         {"bounds": (300, 300, 301, 301), "shape": "text", "caption": "Look here"},
         {"bounds": (200, 200, 260, 240), "shape": "draw", "caption": "", "points": [(200, 200), (230, 240), (260, 210)]}]


def test_marks_appear_together_without_covering_each_other(desktop):
    from PyQt6.QtCore import QRectF
    from widgets.annotation_overlay import MarkBoard
    board = MarkBoard(desktop.window)
    board.show_marks(MARKS, 20, 7)
    assert len(board.visible()) == 4
    captions = [m.caption_area for m in board.visible() if m.caption_area is not None]
    assert len(captions) == 3
    assert not any(a.intersects(b) for i, a in enumerate(captions) for b in captions[i + 1:])
    targets = [QRectF(*b[:2], b[2] - b[0], b[3] - b[1]) for b in (m["bounds"] for m in MARKS)]
    for index, caption in enumerate(captions):
        assert not any(caption.intersects(t) for number, t in enumerate(targets) if number != index)
    for mark in board.visible():
        assert not mark.grab().isNull()
    board._check()
    assert board.visible()
    desktop.rect = (10, 0, 510, 500)  # the window moved
    board._check()
    assert not board.visible() and not board._watch.isActive()


def test_marks_leave_when_another_app_comes_forward(desktop):
    import os
    from widgets.annotation_overlay import MarkBoard
    board = MarkBoard(desktop.window)
    board.show_marks(MARKS[:1], 20, 7)
    desktop.front, desktop.owner = 8, os.getpid()  # our own floating panel is fine
    board._check()
    assert board.visible()
    desktop.owner = os.getpid() + 1
    board._check()
    assert not board.visible()


def test_pointer_never_covers_the_target(desktop):
    from widgets import motion
    from widgets.agent_pointer import AgentPointer
    before = motion.reduced()
    motion.set_reduced(True)
    try:
        mark = AgentPointer()
        mark.travel((200, 220), .2, (10, 10))
        ratio = desktop.app.primaryScreen().devicePixelRatio()
        assert mark.isVisible() and not mark.geometry().contains(round(200 / ratio), round(220 / ratio))
        mark.hide()
        assert not mark.timer.isActive()
        mark.deleteLater()
    finally:
        motion.set_reduced(before)


def test_live_pictures_end_with_the_session(runtime):
    stream = runtime.stream
    assert not stream.active
    stream.live = True
    runtime.set_scope(ScreenScope.WINDOW)
    assert stream.active and stream.interval(SimpleNamespace(observation_interval_ms=6000)) == 1.0
    runtime.set_scope(ScreenScope.OFF)
    assert not stream.active and not stream.enabled


def test_live_button_shares_listens_and_undoes_both(desktop, tmp_path, monkeypatch):
    from PyQt6.QtCore import QObject, pyqtSignal
    from widgets import agent_controls
    toggles = []

    class Window(QObject):
        _muted = True
        wake_get_state = staticmethod(lambda: {"enabled": True, "awake": False})

        def _tap_wake_manual(self):
            toggles.append("woken")

        def _toggle_mute(self):
            self._muted = not self._muted
            toggles.append(self._muted)
    changed = []
    controls = SimpleNamespace(
        window=Window(), _unmuted_for_live=False, runtime=SimpleNamespace(
            stream=SimpleNamespace(live=False), set_scope=changed.append),
        live=agent_controls.button("x", lambda: None), floating=SimpleNamespace(live=agent_controls.button("x", lambda: None)))
    controls._live_agreed = lambda: False
    controls.start_live = lambda: agent_controls.AgentControls.start_live(controls)
    agent_controls.AgentControls.toggle_live(controls)
    assert changed == [] and not controls.runtime.stream.live  # declined: nothing is shared
    controls._live_agreed = lambda: True
    agent_controls.AgentControls.toggle_live(controls)
    agent_controls.AgentControls._show_live(controls)
    assert controls.runtime.stream.live and changed == [ScreenScope.WINDOW] and controls.live.text() == "End live control"
    agent_controls.AgentControls.toggle_live(controls)
    assert changed[-1] == ScreenScope.OFF
    controls.runtime.stream.live = False
    agent_controls.AgentControls._show_live(controls)
    assert toggles == ["woken", False, True] and controls.live.text() == "Start live control"
