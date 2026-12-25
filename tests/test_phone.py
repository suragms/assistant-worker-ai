"""Control from the phone: what it shows, and what reaches the assistant from there."""
import asyncio
import json
import socket
import ssl
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def phone(monkeypatch, tmp_path):
    server = pytest.importorskip("dashboard.server")
    if not server._DEPS_OK:
        pytest.skip("fastapi and uvicorn are optional")
    monkeypatch.setattr(server, "CERTS_DIR", tmp_path / "certs")
    monkeypatch.setattr(server, "UPLOADS_DIR", tmp_path)
    monkeypatch.setattr(server, "_ensure_network_access", lambda port: None)
    return server


@pytest.fixture
def page(phone):
    """The server, and requests to it as the phone's page makes them."""
    pytest.importorskip("httpx")
    from starlette.testclient import TestClient
    server = phone.DashboardServer("Robin")
    client = TestClient(server.app)

    def come_in():
        answer = client.post("/login", json={"pin": server.new_key()}).json()
        client.headers["Authorization"] = f"Bearer {answer['token']}"
        return answer
    return SimpleNamespace(server=server, client=client, come_in=come_in)


def lines(server, count):
    """The first lines a phone gets when it opens its page now."""
    async def read():
        stream = server._follow()
        try:
            return [json.loads(await anext(stream)) for _ in range(count)]
        finally:
            await stream.aclose()
    return asyncio.run(read())


# ── Coming in ────────────────────────────────────────────────────────────────

def test_a_key_opens_the_door_once(page):
    key = page.server.new_key()
    assert page.client.post("/login", json={"pin": "WRONG2"}).status_code == 401
    page.server.on_connect = Mock()
    answer = page.client.post("/login", json={"pin": key.lower()}).json()
    assert answer["ok"] and answer["token"]
    page.server.on_connect.assert_called_once()
    assert page.client.post("/login", json={"pin": key}).status_code == 401, "a key works once"
    again = page.client.post("/api/device-login", json={"device_token": answer["device_token"]}).json()
    assert again["token"] != answer["token"], "the same phone comes back without a new key"


def test_nobody_can_guess_their_way_in(page):
    key = page.server.new_key()
    for _ in range(20):
        assert page.client.post("/login", json={"pin": "WRONG2"}).status_code == 401
    assert page.client.post("/login", json={"pin": key}).status_code == 401, "it is worth nothing any more"
    assert page.come_in()["ok"], "and a new one works"


@pytest.mark.parametrize("method, address", [
    ("get", "/api/events"), ("post", "/api/command"), ("post", "/api/control"), ("post", "/api/voice"),
    ("post", "/api/upload"), ("get", "/api/files"), ("get", "/uploads/a.txt"), ("post", "/api/revoke-devices")])
def test_without_a_key_nothing_is_open(page, method, address):
    assert getattr(page.client, method)(address).status_code == 401
    assert page.server._command_queue.empty() and page.server._phone_audio_queue.empty()


def test_the_code_to_scan_leads_to_the_same_door(phone):
    """The key stands behind the #, which browsers keep to themselves."""
    import main
    server = phone.DashboardServer()
    assistant = SimpleNamespace(_dashboard=server, _loop=None, ui=Mock())
    url, key, whole, _ = main.AssistantWorkerLive._make_remote_key(assistant)
    assert whole == f"{url}/login#{key}"


# ── What the phone shows ─────────────────────────────────────────────────────

def test_a_phone_sees_what_was_said_and_how_things_are_now(phone):
    server = phone.DashboardServer("Robin")
    server.show({"type": "log", "speaker": "user", "text": "What is on my list?"})
    server.show({"type": "caption", "speaker": "assistant", "text": "Two"})
    server.show({"type": "status", "state": "THINKING"})
    server.show({"type": "status", "state": "SPEAKING"})
    hello, words, status = lines(server, 3)
    assert hello["name"] == "Robin"
    assert [(entry["speaker"], entry["text"]) for entry in hello["said"]] == [("user", "What is on my list?")]
    assert words["text"] == "Two"
    assert status["state"] == "SPEAKING", "only the state that holds now"
    server.show({"type": "log", "speaker": "assistant", "text": "Two things."})
    hello, status = lines(server, 2)
    assert hello["said"][-1]["text"] == "Two things." and status["type"] == "status", "words that were said are not live any more"


def test_every_phone_follows_live_and_a_sleeping_one_holds_nothing_up(phone):
    async def run():
        server = phone.DashboardServer()
        awake, asleep = server._follow(), server._follow()
        await anext(awake), await anext(asleep)
        for number in range(phone.BEHIND + 5):
            server.show({"type": "caption", "speaker": "user", "text": str(number)})
            if number % 50 == 0:
                while json.loads(await anext(awake))["text"] != str(number):
                    pass
        assert len(server._phones) == 1, "the sleeping phone was let go"
        left = [line async for line in asleep]
        assert len(left) == phone.BEHIND, "its connection ends, so that it asks again"
        await awake.aclose()
        assert not server._phones
    asyncio.run(run())


def test_open_pages_come_to_an_end_when_the_assistant_quits(phone):
    async def run():
        server = phone.DashboardServer()
        pages = [server._follow() for _ in range(3)]
        for page in pages:
            await anext(page)
        waiting = [asyncio.create_task(anext(page)) for page in pages]
        await asyncio.sleep(0)
        await server._hang_up()
        assert all(task.done() for task in waiting)
        assert [[line async for line in page] for page in pages] == [[], [], []]
    asyncio.run(run())


def test_silence_is_not_mistaken_for_a_lost_connection(phone, monkeypatch):
    monkeypatch.setattr(phone, "HEARTBEAT", .02)

    async def run():
        stream = phone.DashboardServer()._follow()
        await anext(stream)
        assert await anext(stream) == "\n"
        await stream.aclose()
    asyncio.run(run())


# ── What comes from the phone ────────────────────────────────────────────────

def test_words_and_sound_arrive(page):
    page.come_in()
    page.client.post("/api/command", json={"text": " Pause the music "})
    assert page.server._command_queue.get_nowait() == "Pause the music"
    page.client.post("/api/command", json={"text": "  "})
    assert page.server._command_queue.empty()
    page.client.post("/api/voice", content=b"\1\2\3\4\5")
    assert page.server._phone_audio_queue.get_nowait() == b"\1\2\3\4", "whole samples only"


def test_stop_does_not_wait_in_the_queue(page):
    page.come_in()
    page.server.on_control = Mock()
    page.client.post("/api/control", json={"do": "stop"})
    page.server.on_control.assert_called_once_with("stop")
    assert page.server._command_queue.empty()
    assert page.client.post("/api/control", json={"do": "format c:"}).status_code == 400


def test_a_file_from_the_phone_is_kept_under_a_safe_name(page, tmp_path, monkeypatch):
    page.come_in()
    page.server.on_file = Mock()
    for expected in ("holiday.jpg", "holiday_1.jpg"):
        answer = page.client.post("/api/upload", params={"name": "../../holiday.jpg"}, content=b"picture").json()
        assert answer == {"ok": True, "name": expected, "size": 7}
        assert (tmp_path / expected).read_bytes() == b"picture"
        page.server.on_file.assert_called_with(str(tmp_path / expected))
    assert page.server._said[-1] == {"type": "file_received", "name": "holiday_1.jpg", "size": 7}
    token = page.client.headers["Authorization"].removeprefix("Bearer ")
    assert page.client.get("/uploads/holiday.jpg", params={"token": token}).content == b"picture"
    monkeypatch.setattr("dashboard.server.MAX_UPLOAD_MB", 1 / 1024 / 1024)
    refused = page.client.post("/api/upload", params={"name": "big.bin"}, content=b"too much")
    assert refused.status_code == 413 and not (tmp_path / "big.bin").exists()


# ── The assistant's side ─────────────────────────────────────────────────────

def assistant(server, **more):
    import main
    about = dict(
        _dashboard=server, _loop=None, session=object(), _offline_active=False, _offline_voice=Mock(), ui=Mock(),
        _phone_active=False, _speaking_lock=threading.Lock(), _is_speaking=False, _tail_active=lambda: False,
        wake=Mock(), _agent_control_command=lambda text: False, _enqueue_microphone=Mock())
    return SimpleNamespace(**{**about, **more}), main.AssistantWorkerLive


async def work(task, until):
    running = asyncio.create_task(task)
    for _ in range(200):
        if until():
            break
        await asyncio.sleep(.01)
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert until()


def test_what_is_typed_on_the_phone_counts_as_typed_here(phone):
    async def run():
        server = phone.DashboardServer()
        one, live = assistant(server, session=None)
        server._command_queue.put_nowait("Open the calculator")

        def connected():  # it was still connecting when the words came
            one.session = object()
        asyncio.get_running_loop().call_later(.15, connected)
        await work(live._process_dashboard_commands(one), lambda: one.ui.ask.called)
        one.ui.ask.assert_called_once_with("Open the calculator")
        one.wake.assert_called_once()
    asyncio.run(run())


@pytest.mark.parametrize("about", [dict(session=None, _offline_active=True), dict()])
def test_words_from_the_phone_are_not_only_for_gemini(phone, about):
    """Offline and with ChatGPT, Claude or Ollama there is no Gemini session."""
    async def run():
        server = phone.DashboardServer()
        one, live = assistant(server, **about)
        server._command_queue.put_nowait("What time is it?")
        started = time.monotonic()
        await work(live._process_dashboard_commands(one), lambda: one.ui.ask.called)
        assert time.monotonic() - started < 1
    asyncio.run(run())


def test_words_that_nobody_can_answer_yet_are_not_met_with_silence(monkeypatch):
    import main
    monkeypatch.setattr(main, "uses_other_provider", lambda: False)
    one = main.AssistantWorkerLive.__new__(main.AssistantWorkerLive)
    one.ui, one.session, one._loop, one._stopped = Mock(), None, None, threading.Event()
    one._asst_name, one._offline_voice = "Robin", Mock()
    one._offline_mgr = Mock()
    one._offline_mgr.handle_local_intent.return_value = ("", "none")
    one._on_text_command("write a poem about the sea")
    (words,), _ = one.ui.write_log.call_args
    assert "not connected to Gemini" in words
    one._offline_mgr.handle_local_intent.return_value = ("Volume increased.", "volume_up")
    one._on_text_command("louder")
    one.ui.write_log.assert_called_with("Robin: Volume increased.")


def test_a_typed_stop_from_the_phone_stops_at_once(phone):
    async def run():
        server, stopped = phone.DashboardServer(), []
        one, live = assistant(server, session=None, _agent_control_command=lambda text: stopped.append(text) or True)
        server._command_queue.put_nowait("stop")
        await work(live._process_dashboard_commands(one), lambda: bool(stopped))
        one.ui.ask.assert_not_called()
    asyncio.run(run())


def test_the_phones_microphone_is_heard_also_when_it_comes_late(phone):
    """Control from the phone starts long after the conversation did."""
    async def run():
        server = phone.DashboardServer()
        one, live = assistant(server)
        sound = b"\1\0" * 2500
        server._phone_audio_queue.put_nowait(sound)
        await work(live._relay_phone_audio(one), lambda: one._enqueue_microphone.call_count == 3)
        assert b"".join(call.args[0]["data"] for call in one._enqueue_microphone.call_args_list) == sound
        assert one._phone_active, "the computer's own microphone rests meanwhile"
        one.wake.assert_called_once()
    asyncio.run(run())


def test_the_phone_does_not_hear_the_assistants_own_voice(phone):
    async def run():
        server = phone.DashboardServer()
        one, live = assistant(server, _is_speaking=True)
        server._phone_audio_queue.put_nowait(b"\1\0" * 1024)
        await work(live._relay_phone_audio(one), lambda: one._phone_active)
        one._enqueue_microphone.assert_not_called()
    asyncio.run(run())


def test_offline_speech_listens_to_the_phone_as_well(phone):
    async def run():
        server = phone.DashboardServer()
        one, live = assistant(server, session=None, _offline_active=True)
        server._phone_audio_queue.put_nowait(b"\1\0" * 1024)
        await work(live._relay_phone_audio(one), lambda: one._offline_voice.hear.called)
        one._offline_voice.hear.assert_called_once_with(b"\1\0" * 1024)
        one._enqueue_microphone.assert_not_called()
    asyncio.run(run())


def test_offline_the_computers_microphone_rests_while_the_phone_is_used():
    from core.offline_voice import OfflineVoiceService
    service = OfflineVoiceService(Mock(), Mock(), Mock(), lambda: True)
    service._callback(b"computer", 0, None, None)
    service.hear(b"phone")
    service._callback(b"computer", 0, None, None)
    assert [service.audio.get_nowait() for _ in range(service.audio.qsize())] == [b"computer", b"phone"]


# ── The window's side ────────────────────────────────────────────────────────

def test_the_phone_gets_the_conversation_so_far_and_then_everything_live(window, ui, wait_for):
    got = []

    def last(kind):
        return next((message for message in reversed(got) if message["type"] == kind), None)
    window.on_remote_clicked = Mock(return_value=None)
    window._log.append_log("You: Good morning")
    window._log.append_log("SYS: internal")
    window._log.append_log("Assistant Worker: Good morning!")
    window._apply_state("LISTENING")
    ui.phone_control_ready(got.append)
    assert wait_for(lambda: last("status"))
    assert [(m["speaker"], m["text"]) for m in got if m["type"] == "log"] == [
        ("user", "Good morning"), ("assistant", "Good morning!")]
    assert last("status")["state"] == "LISTENING" and not last("status")["busy"]

    ui.set_caption("you", "What is on")
    assert wait_for(lambda: last("caption"))
    assert last("caption") == {"type": "caption", "speaker": "user", "text": "What is on"}
    ui.write_log("You: What is on my list?")
    assert wait_for(lambda: last("log")["text"] == "What is on my list?")
    ui.set_state("SPEAKING")
    assert wait_for(lambda: last("status")["state"] == "SPEAKING")
    assert last("status")["busy"], "there is something to stop"

    window._agent_controls._set_task(words="Typing the date", step=2, total=4)
    assert last("task") == {"type": "task", "words": "Typing the date", "step": 2, "total": 4, "paused": False}
    window._agent_controls._set_task(None)
    assert last("task")["words"] == ""

    ui.show_confirm("Shut down computer", "It closes every app.")
    assert wait_for(lambda: last("question"))
    assert last("question")["text"] == "Shut down computer"
    ui.hide_confirm()
    assert wait_for(lambda: last("question")["text"] == "")


def test_the_phone_is_not_told_about_itself(window, ui, wait_for):
    got = []
    window.on_remote_clicked = Mock(return_value=None)
    ui.phone_control_ready(got.append)
    assert wait_for(lambda: got)
    ui.notify_phone_connected()
    assert wait_for(lambda: any("phone" in words for _, words, _ in window._log.messages()))
    assert not [message for message in got if message["type"] == "log"]


def test_words_and_files_from_the_phone_reach_the_window(window, ui, wait_for, tmp_path):
    heard = []
    window.on_text_command = heard.append
    threading.Thread(target=ui.ask, args=("Open the calculator",)).start()  # it comes from the server's thread
    assert wait_for(lambda: heard == ["Open the calculator"])
    assert window._log.messages()[-1][1] == "Open the calculator"
    file = tmp_path / "report.pdf"
    file.write_bytes(b"x" * 2048)
    ui.file_from_phone(str(file))
    assert wait_for(lambda: ui.current_file == str(file)), "“Summarise this” means the file that just came"
    assert "report.pdf" in window._log.messages()[-1][1]
    assert heard == ["Open the calculator"], "ten holiday pictures must not start ten answers"


# ── Everything together ──────────────────────────────────────────────────────

def test_a_real_phone_connection_from_the_key_to_the_answer(phone, monkeypatch):
    """Over the network, encrypted with the computer's own certificate, and it ends without a trace."""
    import http.client
    import main
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        monkeypatch.setattr(phone, "PORT", probe.getsockname()[1])
    one, live = assistant(None, _dashboard_tasks=[], _asst_name="Robin", _on_phone_connected=Mock())
    one._process_dashboard_commands = lambda: live._process_dashboard_commands(one)
    one._relay_phone_audio = lambda: live._relay_phone_audio(one)
    one._tell_phones = lambda message: live._tell_phones(one, message)
    told = {}

    def from_the_phone(key):
        trust = ssl.create_default_context()
        trust.check_hostname, trust.verify_mode = False, ssl.CERT_NONE

        def connect():
            return http.client.HTTPSConnection("127.0.0.1", phone.PORT, context=trust, timeout=5)

        def post(address, body, **headers):
            line = connect()
            line.request("POST", address, body, headers)
            answer = line.getresponse()
            assert answer.status == 200, (address, answer.status)
            return json.loads(answer.read())
        token = post("/login", json.dumps({"pin": key}), **{"Content-Type": "application/json"})["token"]
        with_token = {"Authorization": f"Bearer {token}"}
        stream = connect()
        stream.request("GET", "/api/events", headers=with_token)
        events = stream.getresponse()
        told["hello"] = json.loads(events.readline())
        post("/api/command", json.dumps({"text": "Pause the music"}), **with_token)
        post("/api/voice", b"\1\0" * 1024, **with_token)
        told["answer"] = json.loads(events.readline())
        told["pages"] = [connect_and_read(connect, address) for address in ("/", "/login", "/static/line.js")]

    def connect_and_read(connect, address):
        line = connect()
        line.request("GET", address)
        answer = line.getresponse()
        return answer.status, len(answer.read())

    async def run():
        one._loop = asyncio.get_running_loop()
        one.ui.home_words = lambda: {"greeting": "Good evening, Sam.", "outlook": "You have 2 open tasks."}
        one.ui.ask.side_effect = lambda text: one._tell_phones({"type": "log", "speaker": "assistant", "text": f"Did: {text}"})
        await main.AssistantWorkerLive._start_dashboard(one)
        assert one._dashboard is not None, one.ui.write_log.call_args
        one.ui.phone_control_ready.assert_called_once_with(one._tell_phones)
        await asyncio.wait_for(asyncio.to_thread(from_the_phone, one._dashboard.new_key()), 20)
        for task in one._dashboard_tasks:
            task.cancel()
        await asyncio.wait_for(asyncio.gather(*one._dashboard_tasks, return_exceptions=True), 5)
    asyncio.run(run())
    assert told["hello"]["name"] == "Robin" and told["hello"]["greeting"] == "Good evening, Sam."
    assert told["answer"]["text"] == "Did: Pause the music"
    assert all(status == 200 and size > 500 for status, size in told["pages"]), told["pages"]
    one._on_phone_connected.assert_called_once()
    one._enqueue_microphone.assert_called_once()
