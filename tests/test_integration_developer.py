"""The developer workflow from end to end: real project, real tools, real approval, real tests run.
Only the AI that writes the closing words is a stand-in."""
import subprocess

import pytest

from core import confirm, jobs, llm_task, observe
from core.agent_runtime import get_runtime
from core.agents import orchestrator
from core.knowledge import projects
from core.workflows import run, store
from core.workflows.templates import TEMPLATES

from tests.test_workflows import finished, fresh, screen, wait_until  # noqa: F401  (fixtures)


@pytest.fixture
def broken_project(tmp_path, monkeypatch):
    repo = tmp_path / "shop"
    (repo / "tests").mkdir(parents=True)
    (repo / "pyproject.toml").write_text('[project]\nname = "shop"\nversion = "0"\n')
    (repo / "shop.py").write_text("def total(prices):\n    return sum(prices) + 1\n")
    (repo / "tests" / "test_shop.py").write_text(
        "from shop import total\n\n\ndef test_total():\n    assert total([2, 3]) == 5\n")
    for command in (["init", "-q"], ["add", "."],
                    ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "start"]):
        subprocess.run(["git", "-C", str(repo), *command], check=True, capture_output=True)
    projects.add("shop", str(repo))
    monkeypatch.setattr(orchestrator, "_tool_runner", None)  # the real tools, through the real gate
    get_runtime().begin_request()
    return repo


def test_a_failing_project_is_found_tested_and_reported(broken_project, screen, monkeypatch):  # noqa: F811
    asked_ai = []
    monkeypatch.setattr(llm_task, "ask", lambda prompt, **kw: (asked_ai.append(prompt), llm_task.Answer(
        "total() adds one too many.", "stand-in"))[1])
    before = (broken_project / "shop.py").read_bytes()
    store.save("Check", TEMPLATES["check the current project"]["steps"])
    job = run.start("Check")
    assert wait_until(lambda: screen, 20), "running the tests was not asked about"
    assert "pytest" in screen[0][1]
    confirm.resolve(True)
    finished(job)

    steps = {s["id"]: s for s in job.data["steps"]}
    assert "test_total" in steps["s2"]["output"], steps["s2"]
    assert steps["s3"]["status"] == "done", steps["s3"]["error"]
    assert "test_total" in asked_ai[0], "the failure did not reach the report"
    assert "adds one too many" in steps["s3"]["output"]
    assert (broken_project / "shop.py").read_bytes() == before, "looking must not change the project"
    assert {e["tool"] for e in observe.entries()} >= {"coding", "write"}
    assert not [e for e in observe.entries() if e["run"] == "chat"], "a plan step was recorded twice"
    jobs.get_manager().shutdown()


def test_the_report_sees_the_failures_at_the_end_of_a_long_run(broken_project, screen, monkeypatch):  # noqa: F811
    (broken_project / "tests" / "test_noisy.py").write_text(
        "def test_noisy():\n    print('x' * 20000)\n    assert False\n")
    asked_ai = []
    monkeypatch.setattr(llm_task, "ask", lambda prompt, **kw: (asked_ai.append(prompt),
                                                              llm_task.Answer("ok", "stand-in"))[1])
    store.save("Check", TEMPLATES["check the current project"]["steps"])
    job = run.start("Check")
    assert wait_until(lambda: screen, 20)
    confirm.resolve(True)
    finished(job)
    assert "FAILED tests/test_shop.py::test_total" in asked_ai[0]
    jobs.get_manager().shutdown()
