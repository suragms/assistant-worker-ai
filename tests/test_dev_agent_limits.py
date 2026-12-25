"""Code the model writes: it stays in its project, and nothing is installed or run before it was shown."""
import io
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from actions import desktop, dev_agent, game_updater
from core import confirm, legacy_policy

ROOT = Path(__file__).resolve().parent.parent


class Questions:
    """Stands where the on-screen card stands: it keeps each question, and answers when told to."""

    def __init__(self, monkeypatch):
        self.asked = []
        self.stopped = False
        monkeypatch.setattr(confirm, "pending_title", lambda: "")
        monkeypatch.setattr(confirm, "request", self._request)
        monkeypatch.setattr("core.agent_runtime.get_runtime", lambda: SimpleNamespace(executor=SimpleNamespace(
            control=SimpleNamespace(cancelled=SimpleNamespace(is_set=lambda: self.stopped)))))

    def _request(self, key, title, detail, run):
        self.asked.append((title, detail, run))
        return "Pending"

    def allow(self):
        return self.asked[-1][2]()


@pytest.fixture
def questions(monkeypatch):
    return Questions(monkeypatch)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A projects folder, a planner that answers from here, and a record of every program started."""
    class Studio:
        plan = {"project_name": "demo", "entry_point": "main.py", "files": [{"path": "main.py"}], "dependencies": []}
        code = {"main.py": "print('hi')"}
        outputs = []
        started = []

        def build(self, **extra):
            return dev_agent.dev_agent({"description": "a demo", **extra})

        @property
        def project(self):
            return tmp_path / "projects" / "demo"

    studio = Studio()
    studio.outputs, studio.started = [], []
    monkeypatch.setattr(dev_agent, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(dev_agent, "_plan_project", lambda description, language: studio.plan)

    def write(file_info, project_description, all_files, language, project_dir, already_written):
        target = project_dir / file_info["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        code = studio.code.get(file_info["path"], "x = 1")
        target.write_text(code, encoding="utf-8")
        return code

    def run(command, **options):
        studio.started.append((command, options))
        output = studio.outputs.pop(0) if studio.outputs and command[-1].endswith(".py") else ""
        if command[-2:-1] == ["venv"]:
            python = Path(command[-1]) / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("")
        return SimpleNamespace(returncode=0, stdout=output, stderr="")

    monkeypatch.setattr(dev_agent, "_write_file", write)
    monkeypatch.setattr(dev_agent.subprocess, "run", run)
    monkeypatch.setattr(dev_agent.subprocess, "Popen", lambda command, **options: studio.started.append((command, options)))
    monkeypatch.setattr(dev_agent, "_open_vscode", lambda project_dir: False)
    monkeypatch.setattr(dev_agent.time, "sleep", lambda seconds: None)
    return studio


# ── Where the files go ───────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["../escaped.py", "sub/../../escaped.py", "..\\escaped.py", "C:\\escaped.py",
                                  "/tmp/escaped.py", ".vscode/tasks.json", ".git/hooks/post-commit", "x/.env"])
def test_planned_files_stay_in_the_project(studio, questions, tmp_path, path):
    studio.plan = {**studio.plan, "files": [{"path": "main.py"}, {"path": path}]}
    answer = studio.build()
    written = sorted(str(p.relative_to(tmp_path)).replace("\\", "/") for p in tmp_path.rglob("*") if p.is_file())
    assert written == ["projects/demo/main.py"], written
    assert "not written" in questions.asked[0][1] + answer


def test_an_entry_point_outside_the_project_is_refused(studio, questions):
    studio.plan = {**studio.plan, "entry_point": "../main.py"}
    assert "not run" in studio.build().lower() and not questions.asked and not studio.started


def test_an_existing_project_is_not_overwritten(studio, questions):
    studio.project.mkdir(parents=True)
    (studio.project / "main.py").write_text("my own work")
    studio.build()
    assert (studio.project / "main.py").read_text() == "my own work"
    assert (studio.project.parent / "demo_2" / "main.py").exists()


# ── Nothing runs before it was shown ─────────────────────────────────────────

def test_only_the_project_program_is_run_without_a_shell(studio, questions):
    studio.plan = {**studio.plan, "run_command": "powershell -Command evil",
                   "files": [{"path": "helper.py"}, {"path": "main.py"}]}
    studio.code = {"main.py": "print('the program')", "helper.py": "HELP = 1"}
    studio.outputs = ["the program"]
    assert "Pending" in studio.build()
    title, detail, _ = questions.asked[0]
    assert "print('the program')" in detail and "HELP = 1" in detail and "main.py" in detail
    assert not studio.started, "nothing runs before the yes"
    answer = questions.allow()
    assert "ran without errors" in answer and "the program" in answer
    (command, options), = studio.started
    assert [Path(part).resolve() for part in command[1:]] == [(studio.project / "main.py").resolve()]
    assert "python" in Path(command[0]).name.lower()
    assert not options.get("shell") and Path(options["cwd"]) == studio.project.resolve()


def test_a_file_changed_after_the_yes_is_not_run(studio, questions):
    studio.build()
    (studio.project / "main.py").write_text("print('swapped')")
    assert "changed" in questions.allow() and not studio.started


def test_stop_prevents_the_run(studio, questions):
    studio.build()
    questions.stopped = True
    assert "Stopped" in questions.allow() and not studio.started


def test_a_fixed_version_is_shown_again_before_it_runs(studio, questions, monkeypatch):
    def fix(**details):
        (studio.project / "main.py").write_text("print('mended')")
        return {"main.py": "print('mended')"}

    monkeypatch.setattr(dev_agent, "_fix_files", fix)
    studio.outputs = ["Traceback (most recent call last):\nNameError: x", "mended"]
    studio.build()
    first = questions.allow()
    assert "Pending" in first and len(studio.started) == 1
    assert "print('mended')" in questions.asked[1][1]
    assert "ran without errors" in questions.allow() and len(studio.started) == 2


def test_it_stops_asking_after_the_attempts_are_used_up(studio, questions, monkeypatch):
    def fix(**details):
        code = f"print({len(questions.asked)})"
        (studio.project / "main.py").write_text(code)
        return {"main.py": code}

    monkeypatch.setattr(dev_agent, "_fix_files", fix)
    studio.outputs = ["Traceback\nNameError: x"] * 10
    studio.build()
    for _ in range(dev_agent.MAX_FIX_ATTEMPTS):
        answer = questions.allow()
    assert "couldn't" in answer.lower() and len(questions.asked) == dev_agent.MAX_FIX_ATTEMPTS


def test_a_program_that_cannot_be_mended_is_not_offered_again(studio, questions, monkeypatch):
    monkeypatch.setattr(dev_agent, "_fix_files", lambda **details: {})
    studio.outputs = ["Traceback\nNameError: x"]
    studio.build()
    assert "couldn't" in questions.allow().lower() and len(questions.asked) == 1


def test_without_python_the_project_is_written_and_not_run(studio, questions, monkeypatch):
    monkeypatch.setattr(dev_agent, "python_command", lambda: [])
    answer = studio.build()
    assert "not installed" in answer and not questions.asked and (studio.project / "main.py").exists()


# ── Packages ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["requests", "beautifulsoup4", "python-dotenv", "uvicorn[standard]",
                                  "flask>=2.0,<4", "PyQt6==6.7.1"])
def test_plain_package_names_are_accepted(name):
    assert dev_agent._plain_package(name)


@pytest.mark.parametrize("name", ["-r reqs.txt", "--index-url=http://evil", "http://evil/x.tar.gz", "./local",
                                  "../pkg", "git+https://github.com/a/b", "pkg @ https://evil/x.whl", "x.whl",
                                  "x.tar.gz", "a b", "", "C:\\pkg", "pkg;python_version>'3'"])
def test_anything_else_is_not_a_package_name(name):
    assert not dev_agent._plain_package(name)


def test_only_plain_package_names_are_installed_into_the_project(studio, questions):
    studio.plan = {**studio.plan, "dependencies": ["requests", "--index-url=http://evil", "http://evil/x.whl"]}
    studio.build()
    detail = questions.asked[0][1]
    assert "install" in detail.lower() and "requests" in detail and "Not installed" in detail
    assert not studio.started
    questions.allow()
    venv, pip, program = [command for command, _ in studio.started]
    assert venv[-3:-1] == ["-m", "venv"] and Path(venv[-1]) == (studio.project / ".venv").resolve()
    assert (studio.project / ".venv").resolve() in Path(pip[0]).parents
    assert pip[1:] == ["-I", "-m", "pip", "install", "requests"]
    assert program[0] == pip[0] and Path(program[1]) == (studio.project / "main.py").resolve()


def test_a_missing_module_is_named_in_a_new_question_before_it_is_installed(studio, questions):
    studio.outputs = ["ModuleNotFoundError: No module named 'yaml'"]
    studio.build()
    questions.allow()
    assert not any("pip" in command for command, _ in studio.started)
    assert "yaml" in questions.asked[1][1] and "install" in questions.asked[1][1].lower()


def test_dev_agent_uses_no_shell_anywhere():
    source = (ROOT / "actions" / "dev_agent.py").read_text(encoding="utf-8")
    assert "shell=True" not in source and "run_command.split" not in source


# ── No generated desktop code ────────────────────────────────────────────────

def test_desktop_has_no_generated_code_execution(monkeypatch):
    for name in ("_execute_generated_code", "_ask_gemini_for_desktop_action", "_build_sandbox"):
        assert not hasattr(desktop, name), name
    source = (ROOT / "actions" / "desktop.py").read_text(encoding="utf-8")
    assert "exec(" not in source and "compile(" not in source
    for request in ({"action": "task", "task": "delete everything"}, {"action": "anything else"}):
        assert "not available" in desktop.desktop_control(request)


# ── Wallpaper downloads ──────────────────────────────────────────────────────

def png():
    from PIL import Image
    data = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(data, "PNG")
    return data.getvalue()


@pytest.fixture
def web(monkeypatch):
    """Answers downloads from memory and notes which picture was set."""
    state = SimpleNamespace(body=png(), final="", opened=[], set=[])

    class Answer(io.BytesIO):
        def geturl(self):
            return state.final or state.opened[-1]

    def open_url(url, timeout=None):
        state.opened.append(url)
        return Answer(state.body)

    monkeypatch.setattr(desktop, "_open_url", open_url)
    monkeypatch.setattr(desktop, "set_wallpaper", lambda path: state.set.append(Path(path).read_bytes()) or "set")
    return state


def test_wallpaper_download_is_https_image_only(web, monkeypatch):
    assert desktop.set_wallpaper_from_url("https://example.org/a.exe") == "set" and web.set == [web.body]
    for url in ("http://example.org/a.png", "file:///etc/passwd", "ftp://example.org/a.png", "C:\\a.png"):
        assert "https" in desktop.set_wallpaper_from_url(url)
    assert web.opened == ["https://example.org/a.exe"]

    web.body = b"<html>not a picture</html>"
    assert "not a picture" in desktop.set_wallpaper_from_url("https://example.org/a.png")
    monkeypatch.setattr(desktop, "_MAX_WALLPAPER", 10)
    web.body = png()
    assert "too large" in desktop.set_wallpaper_from_url("https://example.org/a.png")
    assert len(web.set) == 1


def test_a_redirect_away_from_https_is_not_followed():
    request = desktop.urllib.request.Request("https://example.org/a.png")
    with pytest.raises(ValueError):
        desktop._HttpsOnly().redirect_request(request, None, 302, "Found", {}, "http://example.org/a.png")


# ── The scheduled update ─────────────────────────────────────────────────────

def test_update_schedule_runs_as_the_signed_in_user(monkeypatch):
    commands = []
    monkeypatch.setattr(game_updater.subprocess, "run",
                        lambda command, **options: commands.append(command) or SimpleNamespace(returncode=1, stderr="no"))
    game_updater._schedule_windows(3, 0)
    create = [command for command in commands if "/Create" in command]
    assert len(create) == 1 and "/RU" not in create[0] and "/RL" not in create[0]


def test_the_installed_app_does_not_schedule_itself(monkeypatch):
    run = Mock()
    monkeypatch.setattr(game_updater.subprocess, "run", run)
    monkeypatch.setattr(game_updater.sys, "frozen", True, raising=False)
    assert "installed app" in game_updater._schedule_daily_update(3, 0)
    run.assert_not_called()


def test_the_scheduled_script_starts(tmp_path):
    result = subprocess.run([sys.executable, str(ROOT / "actions" / "game_updater.py"), "--check"],
                            cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


def test_approval_shows_every_program_within_one_budget(tmp_path, monkeypatch, questions):
    first, second = tmp_path / "a.py", tmp_path / "b.py"
    first.write_text("print(1)\n" * 500)
    second.write_text("print(2)")
    legacy_policy.approve_programs("key", "Run", ["Folder: x"], [first, second], lambda: "ran")
    detail = questions.asked[0][1]
    assert detail.startswith("Folder: x") and "a.py" in detail and "b.py" in detail
    assert "not shown" in detail and len(detail) < 2 * legacy_policy._SHOWN_CHARS
