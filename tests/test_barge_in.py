"""Speaking over the answer: only when switched on, only for a sustained voice, and work carries on."""
from types import SimpleNamespace

import main


def app(voice, on, monkeypatch):
    monkeypatch.setattr(main, "load_api_keys", lambda: {"voice_barge_in": on})
    monkeypatch.setattr(main, "_pcm_level", lambda block: .5)
    called = []
    live = main.AssistantWorkerLive.__new__(main.AssistantWorkerLive)
    live._echo = SimpleNamespace(is_user_speech=lambda *a: voice.pop(0), _hist=[1], required_blocks=3)
    live._loop = SimpleNamespace(call_soon_threadsafe=lambda f: called.append(f.__name__))
    return live, called


def test_off_by_default_never_interrupts(monkeypatch):
    live, called = app([True] * 6, False, monkeypatch)
    for _ in range(6):
        live._listen_for_barge_in(b"")
    assert called == []


def test_a_sustained_voice_stops_the_talking_and_a_cough_does_not(monkeypatch):
    live, called = app([True, True, False, True, True, True], True, monkeypatch)
    for _ in range(6):
        live._listen_for_barge_in(b"")
    assert called == ["_stop_talking"]


def test_stopping_the_talk_leaves_tasks_running(monkeypatch):
    live, _ = app([], True, monkeypatch)
    log = []
    live._tool_batch, live._reply_open, live._tool_generation, live._turn_done_event = None, True, 7, None
    live._cut_speech = lambda: log.append("cut")
    live.set_speaking = lambda on: log.append(on)
    live.ui = SimpleNamespace(write_log=log.append)
    live._stop_talking()
    assert live._tool_generation == 7 and live._interrupted and log[:2] == ["cut", False]
