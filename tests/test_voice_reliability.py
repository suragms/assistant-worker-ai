"""Stopping an answer, and a microphone or speaker that goes away. No sound hardware:
the live session and the audio streams are stand-ins."""
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("sounddevice")
from main import AssistantWorkerLive  # noqa: E402


@pytest.fixture
def voice(monkeypatch):
    monkeypatch.setattr("core.agent_runtime.get_runtime", lambda: Mock())
    app = object.__new__(AssistantWorkerLive)
    app.__dict__.update(
        _withdrawn_calls=set(), _interrupted=False, _turn_done_event=None, _last_user_speech=0.0,
        _last_out_logged="", _session_log=[], _vision_close_pending=False, _pending_vision=None,
        _asst_name="Assistant", _tool_generation=0, _offline_voice=Mock(), _out_stream=None, _play_cursor=0.0,
        _out_latency=0.0, _tail_until=0.0, _is_speaking=False, _speaking_lock=threading.Lock(), _out_level=0.0,
        _visemes=Mock(), ui=Mock())
    app._agent_control_command = lambda text: False
    app._compact_session_history = lambda: None
    return app


def message(data=None, said="", heard="", done=False, tool=None):
    content = SimpleNamespace(output_transcription=SimpleNamespace(text=said) if said else None,
                              input_transcription=SimpleNamespace(text=heard) if heard else None,
                              turn_complete=done, interrupted=False)
    calls = SimpleNamespace(function_calls=[SimpleNamespace(id=tool, name="desktop_agent")]) if tool else None
    return SimpleNamespace(session_resumption_update=None, data=data, server_content=content, tool_call=calls,
                           tool_call_cancellation=None)


def listen(app, script):
    """Run the receiving loop over `script`: messages to deliver, and callables to run in between."""
    class Session:
        async def receive(self):
            for item in script:
                if callable(item):
                    await item()
                else:
                    yield item
            raise EOFError

        async def send_tool_response(self, function_responses):
            pass

    async def run():
        app.session, app.audio_in_queue = Session(), asyncio.Queue()
        with pytest.raises(EOFError):
            await app._receive_audio()
    asyncio.run(asyncio.wait_for(run(), 5))


def queued(app):
    heard = []
    while not app.audio_in_queue.empty():
        heard.append(app.audio_in_queue.get_nowait())
    return heard


def step(action):
    async def run():
        action()
    return run


# ── stopping an answer ───────────────────────────────────────────────────────

def test_stop_after_the_whole_answer_has_arrived_does_not_swallow_the_next_one(voice):
    """The service sends an answer faster than it is spoken, so this is the usual time to press Stop."""
    listen(voice, [message(data=b"first"), message(done=True), step(voice.interrupt),
                   message(data=b"next")])
    assert queued(voice) == [b"next"]


def test_stop_in_the_middle_drops_the_rest_of_that_answer_only(voice):
    listen(voice, [message(data=b"one"), step(voice.interrupt), message(data=b"two"), message(done=True),
                   message(data=b"next")])
    assert queued(voice) == [b"next"]


def test_stop_while_it_is_still_thinking_silences_that_answer(voice):
    listen(voice, [message(heard="tell me a story"), step(voice.interrupt), message(data=b"story"),
                   message(done=True), message(data=b"next")])
    assert queued(voice) == [b"next"]


def test_stop_while_a_tool_runs_silences_the_answer_about_it(voice):
    release = None

    async def tool(call):
        nonlocal release
        release = release or asyncio.Event()
        await release.wait()
        return SimpleNamespace(id=call.id)

    async def press_stop_then_let_the_tool_finish():
        nonlocal release
        release = release or asyncio.Event()
        await asyncio.sleep(.02)
        voice.interrupt()
        release.set()
        await asyncio.sleep(.02)
    voice._execute_tool = tool
    listen(voice, [message(tool="a"), message(done=True), press_stop_then_let_the_tool_finish,
                   message(data=b"about the tool"), message(done=True), message(data=b"next")])
    assert queued(voice) == [b"next"]
