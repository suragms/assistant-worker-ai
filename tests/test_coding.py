"""The coding engine, on real git repositories with real test runs. Only the AI's replies are stand-ins."""
import json
import subprocess
import sys
import threading

import pytest

from actions import coding
from core import approvals, confirm, jobs, legacy_policy, llm_task
from core.coding import changes, engine, git
from core.coding.repo import CodeError, Repo


def sh(folder, *arguments):
    subprocess.run(["git", *arguments], cwd=folder, check=True, capture_output=True)


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "shop"
    (folder / "tests").mkdir(parents=True)
    (folder / "price.py").write_text("def total(items):\n    return sum(items) + 1\n")
    (folder / "tests" / "test_price.py").write_text(
        "from price import total\n\ndef test_total():\n    assert total([2, 3]) == 5\n")
    (folder / "conftest.py").write_text("")
    (folder / "requirements.txt").write_text("requests==2.32.0\nflask>=2\n")
    (folder / "app.py").write_text("import flask\nimport numpy\nimport price\n")
    (folder / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n.env\n")
    (folder / ".env").write_text("TOKEN=abc")
    sh(folder, "init", "-q", "-b", "main")
    sh(folder, "config", "user.email", "t@example.com")
    sh(folder, "config", "user.name", "T")
    sh(folder, "add", "-A", "-f", "price.py", "tests", "conftest.py", "requirements.txt", "app.py", ".gitignore")
    sh(folder, "commit", "-q", "-m", "start")
    return folder


FIX = {"plan": ["fix the sum"], "explanation": "The total added one too many.",
       "edits": [{"file": "price.py", "find": "sum(items) + 1", "replace": "sum(items)"}]}


def model(monkeypatch, *edits_replies):
    prompts = []
    queue = list(edits_replies)

    def ask(prompt, **options):
        prompts.append(prompt)
        if "Which files must be read" in prompt:
            text = json.dumps({"files": ["price.py", "../outside.py"]})
        elif "Review this change" in prompt:
            text = "Looks right."
        elif "pull request title" in prompt:
            text = "Fix the total\n\nIt added one."
        else:
            text = json.dumps(queue.pop(0))
        return llm_task.Answer(text, "Claude")

    monkeypatch.setattr(llm_task, "ask", ask)
    return prompts


def allow(monkeypatch, *answers):
    asked = []
    queue = list(answers)

    def ask_and_wait(title, detail, **options):
        asked.append((title, detail))
        return queue.pop(0) if queue else False

    monkeypatch.setattr(approvals, "ask_and_wait", ask_and_wait)
    return asked


def run(project, task="fix the total"):
    manager = jobs.JobManager()
    job = manager.start("coding", task, lambda job: engine.run(job, Repo(project), task))
    assert job.ended.wait(60), job.steps
    return job


def test_inspection_finds_what_the_project_is(project):
    repo = Repo(project)
    assert ".env" not in repo.files() and "price.py" in repo.files()
    assert "Python" in repo.overview() and "pytest" in repo.overview()
    assert repo.search("SUM(") == [("price.py", 2, "return sum(items) + 1")]
    report = repo.dependencies()
    assert "flask" in report and "numpy" in report and "not declared" in report and "requests" not in report
    [(name, line, snippet)] = repo.around_errors(f'File "{project}/price.py", line 2, in total')
    assert (name, line) == ("price.py", 2) and "return sum" in snippet


@pytest.mark.parametrize("name", ["../x.py", "/etc/passwd", ".git/config", ".env", "C:/x", "a/../../x"])
def test_nothing_outside_the_project_or_secret_is_touched(project, name):
    with pytest.raises(CodeError):
        Repo(project).path(name)
    with pytest.raises(CodeError):
        changes.propose(Repo(project), [{"file": name, "content": "x"}])


def test_a_whole_disk_is_not_a_project():
    with pytest.raises(CodeError):
        Repo("/")


def test_an_edit_keeps_the_users_other_lines_and_line_endings(project):
    (project / "price.py").write_bytes(b"def total(items):\r\n    return sum(items) + 1\r\n# my note\r\n")
    proposal = changes.propose(Repo(project), FIX["edits"])
    assert "+    return sum(items)" in proposal.diff
    changes.apply(proposal)
    assert (project / "price.py").read_bytes() == b"def total(items):\r\n    return sum(items)\r\n# my note\r\n"
    assert "Put back" in changes.revert(proposal)
    assert (project / "price.py").read_bytes().endswith(b"+ 1\r\n# my note\r\n")


def test_edits_that_do_not_fit_are_refused(project):
    repo = Repo(project)
    for edit in ({"file": "price.py", "find": "not there", "replace": "x"},
                 {"file": "price.py", "find": "t", "replace": "x"},
                 {"file": "price.py", "content": "overwrite"},
                 {"file": "new.py", "find": "a", "replace": "b"}):
        with pytest.raises(CodeError):
            changes.propose(repo, [edit])


def test_a_file_changed_after_the_diff_stops_the_whole_write(project):
    proposal = changes.propose(Repo(project), [*FIX["edits"], {"file": "new.py", "content": "x = 1\n"}])
    (project / "price.py").write_text("changed meanwhile\n")
    with pytest.raises(CodeError, match="nothing was written"):
        changes.apply(proposal)
    assert not (project / "new.py").exists()


def test_a_task_runs_from_inspection_to_report(project, monkeypatch):
    model(monkeypatch, FIX)
    asked = allow(monkeypatch, True, True)
    job = run(project)
    assert job.state == "done", job.error
    assert job.data["tests"] == "passed" and job.data["files"] == ["price.py"]
    assert [title for title, _ in asked] == ["Code change: fix the total", "Run the tests"]
    assert "-    return sum(items) + 1" in asked[0][1] and "runs the project's code" in asked[1][1]
    assert "Looks right." in job.data["report"] and "Nothing was committed" in job.result
    assert git.log(project, 5).endswith("start")


def test_nothing_is_written_without_a_yes(project, monkeypatch):
    model(monkeypatch, FIX)
    allow(monkeypatch, False)
    job = run(project)
    assert job.state == "failed" and job.error["code"] == "declined"
    assert git.changed_files(project) == []


def test_tests_not_allowed_are_reported_as_not_run(project, monkeypatch):
    model(monkeypatch, FIX)
    allow(monkeypatch, True, False)
    job = run(project)
    assert job.state == "done" and job.data["tests"] == "not run: you did not allow it"


def test_a_failing_test_is_fixed_with_a_new_yes(project, monkeypatch):
    wrong = {"edits": [{"file": "price.py", "find": "sum(items) + 1", "replace": "sum(items) + 2"}]}
    right = {"edits": [{"file": "price.py", "find": "sum(items) + 2", "replace": "sum(items)"}]}
    prompts = model(monkeypatch, wrong, right)
    asked = allow(monkeypatch, True, True, True)
    job = run(project)
    assert job.data["tests"] == "passed", job.data
    assert len(asked) == 3 and any("the failing tests" in p for p in prompts)
    assert "+ 1" in job.data["diff"] and "+ 2" not in job.data["diff"]  # the whole change, start to end
    assert "Put back" in changes.revert(engine.last_change(Repo(project)))
    assert git.changed_files(project) == []


def test_a_failure_that_stays_is_reported_as_a_failure(project, monkeypatch):
    wrong = {"edits": [{"file": "price.py", "find": "sum(items) + 1", "replace": "sum(items) + 2"}]}
    model(monkeypatch, wrong, {"edits": []})
    allow(monkeypatch, True, True)
    job = run(project)
    assert job.data["tests"] == "FAILED" and "FAILED" in job.result and "assert" in job.data["report"]


def test_a_test_run_is_stopped_with_what_it_started_and_gets_no_keys(project, monkeypatch):
    monkeypatch.setenv("MY_API_KEY", "secret")
    passed, output = engine.run_tests(Repo(project), [sys.executable, "-c",
                                      "import os; print(os.environ.get('MY_API_KEY'))"])
    assert passed and output == "None"
    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    passed, output = engine.run_tests(Repo(project), [sys.executable, "-c", "import time; time.sleep(30)"],
                                      stop.is_set)
    assert not passed and "Stopped by you." in output


def test_risky_lines_are_pointed_out():
    diff = "+++ b/a.py\n+password = 'hunter2hunter2'\n+subprocess.run(x, shell=True)\n+print(1)\n-eval(x)"
    found = changes.concerns(diff)
    assert len(found) == 2 and "password or key" in found[0] and "shell" in found[1]


def test_a_repository_that_would_run_programs_gets_no_git_command(project, tmp_path):
    marker = tmp_path / "ran"
    sh(project, "config", "filter.x.clean", f"touch {marker}; cat")
    (project / ".gitattributes").write_text("*.py filter=x\n")
    (project / "price.py").write_text("changed\n")
    for action in ("git_status", "git_diff", "review"):
        said = coding.handle({"action": action, "folder": str(project)})
        assert "filter.x.clean" in said
    assert "price.py" in Repo(project).files() and not marker.exists()


def test_hooks_do_not_run(project, tmp_path):
    marker = tmp_path / "ran"
    hook = project / ".git" / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    git.create_branch(project, "work")
    (project / "price.py").write_text("changed\n")
    git.commit(project, ["price.py"], "change")
    assert not marker.exists()


@pytest.fixture
def screen():
    before = (confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending)
    shown = []
    confirm.bind(lambda title, detail: shown.append((title, detail)), lambda: None)
    confirm._pending = None
    yield shown
    confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending = before


def answer_yes(screen):
    done = threading.Event()
    results = []
    confirm._done_cb = lambda title, result: (results.append(result), done.set())
    confirm.resolve(True)
    assert done.wait(20)
    return results[0]


def test_commit_and_push_wait_for_a_yes_and_take_only_the_named_files(project, screen, tmp_path):
    remote = tmp_path / "remote.git"
    sh(tmp_path, "init", "-q", "--bare", str(remote))
    sh(project, "remote", "add", "origin", str(remote))
    (project / "price.py").write_text("def total(items):\n    return sum(items)\n")
    (project / "notes.txt").write_text("mine")
    folder = str(project)

    assert "which files" in coding.handle({"action": "commit", "folder": folder, "message": "m"}).lower()
    coding.handle({"action": "branch", "folder": folder, "branch": "fix/total"})
    assert git.branch(project) == "main"
    answer_yes(screen)
    assert git.branch(project) == "fix/total"
    said = coding.handle({"action": "commit", "folder": folder, "message": "Fix", "files": ["price.py"]})
    assert said.startswith("[CONFIRMATION_PENDING]") and git.changed_files(project) == ["price.py", "notes.txt"]
    assert "price.py" in screen[-1][1] and "notes.txt" not in screen[-1][1]
    assert answer_yes(screen).startswith("Committed 1 file")
    assert git.changed_files(project) == ["notes.txt"]
    coding.handle({"action": "push", "folder": folder})
    assert answer_yes(screen) == "Pushed fix/total."

    sh(project, "switch", "-q", "main")
    coding.handle({"action": "push", "folder": folder})
    assert "main branch" in answer_yes(screen)


def test_a_key_file_is_never_committed(project, screen):
    (project / "server.pem").write_text("key")
    said = coding.handle({"action": "commit", "folder": str(project), "message": "m", "files": ["server.pem"]})
    assert "key" in said.lower() and not screen


def test_pull_request_text_needs_a_branch(project, monkeypatch):
    model(monkeypatch)
    assert "branch of its own" in coding.handle({"action": "pull_request", "folder": str(project)})
    git.create_branch(project, "work")
    (project / "price.py").write_text("x = 1\n")
    git.commit(project, ["price.py"], "Change price")
    sh(project, "remote", "add", "origin", "https://github.com/example/shop.git")
    said = coding.handle({"action": "pull_request", "folder": str(project)})
    assert said.startswith("Fix the total") and "github.com/example/shop/compare/main...work" in said


def test_only_known_coding_actions_run_without_the_gate_asking():
    for action in coding.TOOL["parameters"]["properties"]["action"]["enum"]:
        assert legacy_policy._reasons_to_ask("coding", action, {}) is None
    assert legacy_policy._reasons_to_ask("coding", "reset", {}) == []


def test_running_the_tests_asks_first_and_says_where_they_fail(project):
    before = (confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending)
    shown, outcome, ended = [], [], threading.Event()
    confirm.bind(lambda title, detail: shown.append(detail), lambda: None)
    confirm._pending = None
    try:
        said = coding.handle({"action": "test", "folder": str(project)})
        assert said.startswith("[CONFIRMATION_PENDING]") and "pytest" in shown[0]
        confirm.follow(lambda result: (outcome.append(result), ended.set()), ended.set)
        confirm.resolve(True)
        assert ended.wait(60)
    finally:
        confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending = before
    assert "Tests FAILED" in outcome[0] and "Where the errors point" in outcome[0] and "test_price.py" in outcome[0]
