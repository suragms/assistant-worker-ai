"""Stopping an answer, and a microphone or speaker that goes away. No sound hardware:
the live session and the audio streams are stand-ins."""
import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sounddevice = pytest.importorskip("sounddevice")
import main  # noqa: E402
from main import AssistantWorkerLive  # noqa: E402


@pytest.fixture
def voice(monkeypatch):
    monkeypatch.setattr("core.agent_runtime.get_runtime", lambda: Mock())
    app = object.__new__(AssistantWorkerLive)
    app.__dict__.update(
        _withdrawn_calls=set(), _interrupted=False, _turn_done_event=None, _last_user_speech=0.0,
        _last_out_logged="", _session_log=[], _vision_close_pending=False, _pending_vision=None,
        _asst_name="Assistant", _stopped=threading.Event(), _tool_generation=0, _offline_voice=Mock(), _out_stream=None, _play_cursor=0.0,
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


# ── a microphone or speaker that goes away ───────────────────────────────────

class Microphone:
    """Stands in for sd.InputStream. A live one calls back all the time, also in silence."""

    def __init__(self, callback, alive):
        self.callback, self.alive, self.open = callback, alive, False

    def __enter__(self):
        self.open = True
        if self.alive:
            def calls():
                while self.open:
                    self.callback(b"", 0, None, None)
                    time.sleep(.02)
            threading.Thread(target=calls, daemon=True).start()
        return self

    def __exit__(self, *args):
        self.open = False


def sound(monkeypatch, **streams):
    """Replace the sound library in main, keeping its error type."""
    monkeypatch.setattr(main, "sd", SimpleNamespace(PortAudioError=sounddevice.PortAudioError, **streams))
    monkeypatch.setattr(main, "get_input_device", lambda: "")
    monkeypatch.setattr(main, "get_output_device", lambda: "")


def microphone(app, monkeypatch, alive=True, error=False):
    def open_stream(callback=None, **kwargs):
        if error:
            raise sounddevice.PortAudioError("no input device")
        return Microphone(callback, alive)
    sound(monkeypatch, InputStream=open_stream)
    app.MIC_SILENT_SECONDS = .3
    app.__dict__.update(_wake_enabled=True, _awake=False, _wake_detector=None, _mic_stream=None)
    app.request_reconnect = Mock()


def lines(app):
    return " | ".join(call.args[0] for call in app.ui.write_log.call_args_list)


def test_a_microphone_that_stops_responding_is_reopened_once_and_then_reported(voice, monkeypatch):
    microphone(voice, monkeypatch, alive=False)
    asyncio.run(asyncio.wait_for(voice._listen_audio(), 3))
    voice.request_reconnect.assert_called_once_with(keep_context=True, reason="microphone")
    assert "stopped responding" in lines(voice)
    asyncio.run(asyncio.wait_for(voice._listen_audio(), 3))  # still dead after reopening
    voice.request_reconnect.assert_called_once()
    assert "not working" in lines(voice) and "still type" in lines(voice)


def test_a_working_microphone_is_left_alone(voice, monkeypatch):
    microphone(voice, monkeypatch)
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(asyncio.wait_for(voice._listen_audio(), 1))
    voice.request_reconnect.assert_not_called()


def test_closing_the_app_is_not_taken_for_a_lost_microphone(voice, monkeypatch):
    microphone(voice, monkeypatch, alive=False)
    voice._stopped.set()
    asyncio.run(asyncio.wait_for(voice._listen_audio(), 3))
    voice.request_reconnect.assert_not_called()


def test_having_no_microphone_does_not_end_the_session(voice, monkeypatch):
    microphone(voice, monkeypatch, error=True)
    asyncio.run(asyncio.wait_for(voice._listen_audio(), 3))  # returns instead of raising
    assert "No microphone can be used" in lines(voice)


class Speaker:
    def __init__(self, broken):
        self.broken, self.written, self.latency = broken, [], 0.0

    def start(self):
        pass

    stop = close = abort = start

    def write(self, data):
        if self.broken:
            raise sounddevice.PortAudioError("device unavailable")
        self.written.append(data)


def play(app, monkeypatch, *broken):
    """Play ten pieces of audio; the streams opened are broken or not as listed."""
    opened = []

    def open_stream(**kwargs):
        opened.append(Speaker(broken[min(len(opened), len(broken) - 1)]))
        return opened[-1]
    sound(monkeypatch, RawOutputStream=open_stream)
    app.__dict__.update(_current_volume=1.0, _target_volume=1.0, _echo=Mock())

    async def run():
        app.audio_in_queue = asyncio.Queue()
        for _ in range(10):
            app.audio_in_queue.put_nowait(b"\x00\x00" * 2400)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(app._play_audio(), 1.5)  # it keeps running
    asyncio.run(run())
    return opened


def test_a_speaker_that_stops_working_is_replaced_by_the_standard_one(voice, monkeypatch):
    first, second = play(voice, monkeypatch, True, False)
    assert second.written and "switched to the standard one" in lines(voice)


def test_when_no_speaker_works_it_says_so_once(voice, monkeypatch, caplog):
    opened = play(voice, monkeypatch, True)
    assert len(opened) == 2 and lines(voice).count("No speaker can be used") == 1
    assert "PortAudioError" in caplog.text and "device unavailable" in caplog.text
    assert caplog.text.count("Speaker stopped taking sound") == 2  # once for each speaker, not each piece
