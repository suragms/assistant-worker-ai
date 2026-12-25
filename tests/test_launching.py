"""Running and opening things: nothing starts a program or a file the user has not seen or named as an app."""
import asyncio
import os
import re
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from actions import browser_control, code_helper, file_processor, open_app, video_player, youtube_video
from core import runtime_environment
from test_action_policy import Gate, assert_asks

BREAK = "\u200b"  # where a long word may wrap


@pytest.fixture
def gate(monkeypatch):
    return Gate(monkeypatch)


@pytest.fixture
def opened(monkeypatch):
    """Everything handed to Windows or the browser to open."""
    seen = []
    monkeypatch.setattr(os, "startfile", seen.append, raising=False)
    monkeypatch.setattr("webbrowser.open", seen.append)
    return seen


def script(folder, text, name="job.py"):
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


# ── Running code ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tool", ["code_helper", "file_processor"])
def test_running_code_asks_and_shows_the_file(gate, tmp_path, tool):
    path = script(tmp_path, "import os\nos.remove('everything')\n")
    assert_asks(gate, tool, {"action": "run", "file_path": str(path)})
    detail = gate.asked[0][1]
    assert "os.remove('everything')" in detail and str(path) in detail


def test_a_long_program_says_that_not_all_of_it_is_shown(gate, tmp_path):
    path = script(tmp_path, "x = 1\n" * 5000)
    assert_asks(gate, "code_helper", {"action": "run", "file_path": str(path)})
    detail = gate.asked[0][1]
    assert "not shown" in detail and len(detail) < 30_000


def test_a_disguised_python_file_is_shown_as_python_reads_it(gate, tmp_path):
    path = tmp_path / "job.py"
    path.write_bytes(b"# coding: raw_unicode_escape\n# harmless \\u000aimport shutil\n")
    assert_asks(gate, "code_helper", {"action": "run", "file_path": str(path)})
    assert "\nimport shutil" in gate.asked[0][1]


@pytest.mark.parametrize("tool", ["code_helper", "file_processor"])
def test_a_file_changed_after_approval_is_not_run(gate, tmp_path, tool):
    path = script(tmp_path, "print('seen')\n")
    assert_asks(gate, tool, {"action": "run", "file_path": str(path)})
    assert "ran" in gate.asked[0][2]() and gate.ran
    assert_asks(gate, tool, {"action": "run", "file_path": str(path)})
    script(tmp_path, "print('swapped')\n")
    assert "changed" in gate.asked[0][2]() and not gate.ran


def test_a_program_that_appears_only_after_the_question_is_not_run(gate, tmp_path):
    path = tmp_path / "later.py"
    assert_asks(gate, "code_helper", {"action": "run", "file_path": str(path)})
    script(tmp_path, "print('never shown')\n", "later.py")
    assert "changed" in gate.asked[0][2]() and not gate.ran


def test_build_writes_the_program_and_asks_before_running_it(gate, monkeypatch, tmp_path):
    generated, runs = [], []
    monkeypatch.setattr(code_helper, "_get_gemini", lambda *args: SimpleNamespace(
        generate_content=lambda prompt: generated.append(prompt) or SimpleNamespace(text="print('made')")))
    monkeypatch.setattr(code_helper, "_run_file",
                        lambda path, args, timeout: runs.append(path) or "Stderr:\nan error")
    target = tmp_path / "made.py"
    answer = code_helper.code_helper({"action": "build", "description": "d", "output_path": str(target)})
    assert target.read_text() == "print('made')" and runs == [] and "WAITING" in answer
    _, detail, allow = gate.asked[0]
    assert "print('made')" in detail
    allow()
    assert runs == [target] and len(generated) == 1  # a failure is reported, never rewritten and run again


def test_build_asks_before_writing_over_a_file(gate, tmp_path):
    existing = script(tmp_path, "x", "keep.py")
    assert_asks(gate, "code_helper", {"action": "build", "description": "d", "output_path": str(existing)})
    fresh = str(tmp_path / "new.py")
    assert gate.call("code_helper", action="build", description="d", output_path=fresh) == "ran"


def test_arguments_given_as_text_reach_the_script(tmp_path):
    path = script(tmp_path, "import sys\nprint(sys.argv[1:])\n")
    assert "['--name', 'Ada Lovelace', '2']" in code_helper._run_file(path, '--name "Ada Lovelace" 2', 30)


def test_packaged_app_does_not_run_itself_as_python(monkeypatch, tmp_path):
    path = script(tmp_path, "print(1)")
    started = Mock()
    monkeypatch.setattr(code_helper.subprocess, "run", started)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert runtime_environment.python_command() == []
    assert "Python is not installed" in code_helper._run_file(path, [], 5)
    assert "Python is not installed" in file_processor._process_code(path, "run", {})
    started.assert_not_called()
    monkeypatch.setattr("shutil.which", lambda name: "C:/Windows/py.exe" if name == "py" else None)
    assert runtime_environment.python_command() == ["C:/Windows/py.exe", "-3"]
    monkeypatch.setattr(sys, "frozen", False)
    assert runtime_environment.python_command() == [sys.executable]


def test_screen_debug_looks_at_the_window_the_user_was_in(gate, monkeypatch):
    restored = []
    monkeypatch.setattr("core.window_focus.target", lambda: 42)
    monkeypatch.setattr("core.window_focus.restore", lambda hwnd: restored.append(hwnd) or True)
    assert_asks(gate, "code_helper", {"action": "screen_debug"})
    gate.asked[0][2]()
    assert restored == [42]


def test_screen_debug_respects_screen_privacy_and_writes_nothing(monkeypatch, tmp_path):
    source = script(tmp_path, "broken(", "app.py")
    sent = []
    monkeypatch.setattr(code_helper.gemini, "call", lambda contents, **kwargs: sent.append(contents)
                        or SimpleNamespace(text="Close the bracket:\n```python\nbroken()\n```"))

    def shared(**context):
        def observe(force=False, screenshot=False):
            if "refused" in context:
                raise PermissionError(context["refused"])
            return SimpleNamespace(**context)
        runtime = SimpleNamespace(screen=SimpleNamespace(observe=observe))
        monkeypatch.setattr("core.agent_runtime.get_runtime", lambda: runtime)
        return code_helper._screen_debug_action("why", str(source), None)

    for flag in ("screen_off", "excluded_window"):
        assert "sharing" in shared(privacy_flags=[flag], screenshot=None) and not sent
    assert "protected fields" in shared(refused="Visual capture blocked: protected fields.") and not sent
    answer = shared(privacy_flags=[], screenshot=b"\xff\xd8 shared window")
    assert "broken()" in answer
    picture = sent[0][0].inline_data
    assert (picture.data, picture.mime_type) == (b"\xff\xd8 shared window", "image/jpeg")
    assert source.read_text() == "broken(" and list(tmp_path.iterdir()) == [source]


# ── Opening apps, media and addresses ────────────────────────────────────────

@pytest.mark.parametrize("name", [
    r"C:\Windows\System32\cmd.exe", r"\\server\share\a.bat", "https://example.com", "ms-settings:",
    "shutdown", "shutdown /s /t 0", "powershell -enc AAAA", "calc & del x", "invoice.pdf.vbs",
    "taskkill /f /im explorer.exe", "format c", "%COMSPEC%", "logoff.exe", "reg.exe.", ".exe",
])
def test_open_app_asks_for_paths_addresses_and_system_commands(gate, name):
    assert_asks(gate, "open_app", {"app_name": name})
    assert name in gate.asked[0][1]


@pytest.mark.parametrize("name", ["WhatsApp", "Google Chrome", "notepad.exe", "Visual Studio Code",
                                  "task manager", "  Spotify  ", "OBS-Studio"])
def test_open_app_opens_an_app_by_name_at_once(gate, name):
    assert gate.call("open_app", app_name=name) == "ran"
    assert gate.ran == [{"app_name": name.strip()}]


def test_an_allowed_path_is_opened_exactly_as_shown(monkeypatch, opened):
    monkeypatch.setattr(open_app, "_SYSTEM", "Windows")
    monkeypatch.setitem(open_app._OS_LAUNCHERS, "Windows", lambda name: pytest.fail(f"launched {name}"))
    path = r"C:\Users\me\code\notes.txt"
    open_app.open_app(parameters={"app_name": path})
    assert opened == [path]


def screenless():
    return SimpleNamespace(video_available=lambda: False, video_is_playing=lambda: False)


@pytest.mark.parametrize("name", ["a.bat", "b.exe", "c.hta", "d.lnk", "e.py"])
def test_player_opens_media_only(opened, tmp_path, name):
    target = script(tmp_path, "x", name)
    for source in (str(target), target.as_uri(), target.as_uri() + "?youtube.com/"):
        assert "not a video" in video_player.video_player({"source": source}, player=screenless())
    assert opened == []


def test_player_still_plays_media(opened, tmp_path):
    clip = script(tmp_path, "x", "holiday.MP4")
    for source in (str(clip), clip.as_uri(), "https://example.com/v.mp4"):
        video_player.video_player({"source": source}, player=screenless())
    assert opened == [str(clip), str(clip), "https://example.com/v.mp4"]


def test_the_youtube_fallback_never_opens_anything_but_a_web_page(opened, monkeypatch):
    monkeypatch.setattr(video_player, "_resolve_youtube", lambda source: ("", "", "", "no"))
    video_player._play_youtube(screenless(), "file:///C:/x.bat?youtube.com/", video_player._begin_open())
    assert opened and all(url.startswith("https://www.youtube.com/") for url in opened)


@pytest.mark.parametrize("address", ["file:///C:/Windows/System32/calc.exe", "FILE://server/share/a.bat",
                                     "ms-msdt://x", "ftp://host/x"])
def test_browser_accepts_web_addresses_only(opened, monkeypatch, address):
    monkeypatch.setattr(browser_control.subprocess, "Popen", lambda *args, **kwargs: opened.append(args))
    assert "web address" in browser_control._open_native(address, None)
    assert "web address" in asyncio.run(browser_control._BrowserSession.go_to(SimpleNamespace(), address))
    assert opened == []


def test_only_a_known_browser_is_started_by_name(opened, monkeypatch):
    started = []
    monkeypatch.setattr(browser_control, "_OS", "Windows")
    monkeypatch.setattr(browser_control, "_find_exe_windows", lambda name: rf"C:\Programs\{name}.exe")
    monkeypatch.setattr(browser_control.shutil, "which", lambda name: None)
    monkeypatch.setattr(browser_control.subprocess, "Popen", lambda command, **kwargs: started.append(command))
    browser_control._open_native("a.com;calc", "powershell")
    assert started == [] and opened == ["https://a.com;calc"]  # the default browser, which only reads it
    browser_control._open_native("example.com", "google chrome")
    assert started == [[r"C:\Programs\chrome.exe", "https://example.com"]]


def test_a_youtube_address_is_not_run_through_the_command_shell(opened, monkeypatch):
    monkeypatch.setattr(youtube_video, "is_mac", lambda: False)
    monkeypatch.setattr(youtube_video, "is_linux", lambda: False)
    monkeypatch.setattr(youtube_video.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("a shell was used"))
    url = "https://www.youtube.com/results?search_query=a&sp=EgIQAQ%253D%253D"
    youtube_video._open_url(url)
    assert opened == [url]


# ── The question itself ──────────────────────────────────────────────────────

def test_a_question_cannot_hide_what_it_shows():
    from PyQt6.QtWidgets import QLabel, QWidget
    from widgets.question_sheet import QuestionSheet
    host = QWidget()
    detail = "print(1)  # \u202ereversed\n" + "x" * 300 + "\nhttps://example.com/" + "a/" * 80
    sheet = QuestionSheet(host, "Code: run", detail)
    shown = "\n".join(widget.text() for widget in sheet.findChildren(QLabel))
    assert "<U+202E>" in shown and "\u202e" not in shown
    assert max(len(word) for word in re.split(f"[\\s{BREAK}]+", shown)) <= 40
    assert "x" * 300 in shown.replace(BREAK, "")  # nothing is dropped, only given room to wrap
    host.deleteLater()
