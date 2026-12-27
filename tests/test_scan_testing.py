"""A repository scan and test reports that state only what was found."""
import subprocess

from core.coding import engine, scan, testing
from core.coding.repo import Repo


def project(tmp_path, files):
    root = tmp_path / "project"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return Repo(root)


FILES = {
    "app.py": "import os\n\ndef add(item, bag=[]):\n    try:\n        bag.append(item)\n    except:\n        pass\n"
              "    return eval(item)\n\nTOKEN = 'ghp_abcdefghijklmnopqrstuvwxyz0123456789'\n",
    "broken.py": "def oops(:\n",
    "shop.py": "def total(x):\n    return x\n",
    "tests/test_shop.py": "from shop import total\n\ndef test_total():\n    assert total(1) == 1\n",
}


def test_scan_orders_by_severity_and_never_shows_a_secret(tmp_path):
    found = scan.scan(project(tmp_path, FILES))
    whats = [(f["severity"], f["file"], f["line"]) for f in found]
    assert whats[0][0] == "high" and ("high", "broken.py", 1) in whats
    said = scan.report(found)
    assert "ghp_" not in said and "runs text as code" in said and "Plan" in said
    assert any(f["file"] == "app.py" and f["line"] == 3 and "default" in f["what"] for f in found)
    assert any(f["line"] == 6 and "except" in f["what"] for f in found)
    assert not any(f["file"] == "shop.py" for f in found)


def test_a_clean_project_is_not_given_problems(tmp_path):
    repo = project(tmp_path, {"a.py": "def f():\n    return 1\n"})
    assert scan.scan(repo) == [] and "found nothing" in scan.report([])


def test_failures_are_sorted_into_kinds():
    output = ("FAILED tests/test_a.py::test_one - assert 1 == 2\n"
              "FAILED tests/test_a.py::test_two - ModuleNotFoundError: No module named 'x'\n"
              "ERROR tests/test_b.py - TimeoutError\n"
              "=== 2 failed, 5 passed, 1 skipped, 1 error in 0.5s ===\n")
    found = testing.summarise(output)
    assert found["counts"] == {"failed": 2, "passed": 5, "skipped": 1, "error": 1}
    assert [f["kind"] for f in found["failures"]] == ["assertion", "missing dependency", "timeout"]
    assert testing.summarise("garbage")["counts"] == {}


def test_tests_that_change_their_answer_are_called_unreliable():
    one = "FAILED t.py::a - assert 0\n=== 1 failed, 1 passed in 1s ==="
    two = "=== 2 passed in 1s ==="
    assert testing.compare(one, two) == ["t.py::a"]
    assert testing.compare(two, two) == []


def test_untested_modules_and_no_invented_coverage(tmp_path):
    repo = project(tmp_path, FILES)
    assert testing.untested(repo) == ["app.py", "broken.py"]
    assert "No coverage report" in testing.coverage(repo)
    (repo.root / "coverage.xml").write_text('<coverage line-rate="0.425"></coverage>', encoding="utf-8")
    said = testing.coverage(Repo(repo.root))
    assert "42%" in said or "43%" in said


def test_a_change_on_the_main_branch_goes_to_a_branch_of_its_own(tmp_path, monkeypatch):
    from core import approvals, jobs
    from core.coding import changes, git
    repo = project(tmp_path, {"shop.py": "def total(x):\n    return x\n", "mine.txt": "a\n"})
    for command in (["init", "-q", "-b", "main"], ["add", "-A"],
                    ["-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "start"]):
        subprocess.run(["git", "-C", str(repo.root), *command], check=True)
    (repo.root / "mine.txt").write_text("my own work\n", encoding="utf-8")
    asked = []
    monkeypatch.setattr(approvals, "ask_and_wait", lambda title, detail, **k: asked.append(detail) or True)
    proposal = changes.propose(repo, [{"file": "shop.py", "find": "return x", "replace": "return x + 1"}])
    engine._approve_and_write(jobs.Job("coding", "c"), proposal, "Code change: add one!", repo)
    assert git.branch(repo.root) == "assistant/add-one" and "assistant/add-one" in asked[0]
    assert (repo.root / "mine.txt").read_text(encoding="utf-8") == "my own work\n"


def test_a_refused_change_makes_no_branch(tmp_path, monkeypatch):
    import pytest

    from core import approvals, jobs
    from core.coding import changes, git
    repo = project(tmp_path, {"shop.py": "x = 1\n"})
    subprocess.run(["git", "-C", str(repo.root), "init", "-q", "-b", "main"], check=True)
    monkeypatch.setattr(approvals, "ask_and_wait", lambda *a, **k: False)
    proposal = changes.propose(repo, [{"file": "shop.py", "find": "1", "replace": "2"}])
    with pytest.raises(jobs.JobError):
        engine._approve_and_write(jobs.Job("coding", "c"), proposal, "Code change: two", repo)
    assert git.branch(repo.root) == "main" and (repo.root / "shop.py").read_text() == "x = 1\n"
