"""Error reports keep what is known apart from what is guessed; health checks say what to do."""
import json
import os

import pytest

from core import debugger, health
from core.coding.repo import Repo

TRACE = '''Traceback (most recent call last):
  File "{root}/app.py", line 3, in <module>
    import requests
ModuleNotFoundError: No module named 'requests'
'''


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "FILE", tmp_path / "health.json")
    monkeypatch.setattr(health, "DATA_DIR", tmp_path / "data")
    (tmp_path / "data").mkdir()


def project(tmp_path, **files):
    root = tmp_path / "project"
    root.mkdir()
    for name, text in files.items():
        (root / name.replace("_dot_", ".")).write_text(text, encoding="utf-8")
    return Repo(root)


def test_missing_module_is_confirmed_and_the_reason_is_only_possible(tmp_path):
    repo = project(tmp_path, app_dot_py="x = 1\n\nimport requests\n", requirements_dot_txt="flask==3.0\n")
    found = debugger.analyse(TRACE.format(root=repo.root.as_posix()), repo)
    assert found["error"] == "ModuleNotFoundError: No module named 'requests'"
    assert any("could not import requests" in line for line in found["confirmed"])
    assert any("not declared" in line for line in found["confirmed"])
    assert any("not installed" in line for line in found["possible"])
    assert not any("not installed" in line for line in found["confirmed"])
    assert found["where"] == [("app.py", 3)]
    text = debugger.report(found)
    assert text.index("Confirmed") < text.index("Possible") and "Nothing was changed" in text


@pytest.mark.parametrize("line,kind", [
    ("KeyError: 'total'", "missing key"),
    ("sqlite3.OperationalError: database is locked", "database"),
    ("urllib.error.HTTPError: HTTP Error 429: Too Many Requests", "api limit"),
    ("requests.exceptions.ConnectionError: Max retries exceeded", "network"),
    ("json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)", "bad data"),
    ("TypeError: 'NoneType' object is not subscriptable", "empty value"),
    ("PermissionError: [WinError 5] Access is denied: 'C:\\\\x'", "permission"),
    ("something nobody has seen", "unknown"),
])
def test_kinds_of_error(line, kind):
    assert debugger.analyse(line)["kind"] == kind


def test_a_log_is_read_for_repeated_errors():
    log = "\n".join(["2027-01-01 10:00:00 [ERROR   ] sync: timeout after 30 s",
                     "2027-01-01 10:00:05 [INFO    ] sync: started",
                     "2027-01-01 10:01:00 [ERROR   ] sync: timeout after 31 s"])
    [group] = debugger.repeated(log)
    assert group["count"] == 2 and group["first"].endswith("10:00:00") and group["last"].endswith("10:01:00")


def test_a_key_in_an_error_is_not_repeated():
    said = debugger.report(debugger.analyse("ValueError: bad key sk-abcdefghijklmnopqrstuvwx"))
    assert "sk-abc" not in said


def test_health_reports_a_damaged_file_and_recovery_sets_it_aside(tmp_path):
    broken = health.DATA_DIR / "goals.json"
    broken.write_text("{not json", encoding="utf-8")
    old = health.DATA_DIR / ".goals.json-abc.tmp"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (1, 1))
    fresh = health.DATA_DIR / ".notes.json-new.tmp"
    fresh.write_text("x", encoding="utf-8")

    found = {c["name"]: c for c in health.run()}
    assert found["Stored data"]["status"] == "failed" and "goals.json" in found["Stored data"]["detail"]
    assert found["Stored data"]["advice"]
    assert broken.exists(), "checking changes nothing"

    done = " ".join(health.recover())
    assert not broken.exists() and len(list(health.DATA_DIR.glob("goals.damaged-*.json"))) == 1
    assert not old.exists() and fresh.exists() and "goals.json" in done
    assert {c["name"]: c for c in health.run()}["Stored data"]["status"] == "ok"
    assert len(health.history()) == 2 and "Stored data" not in health.history()[0]["failed"]


def test_a_check_that_breaks_does_not_hide_the_others(monkeypatch):
    def boom():
        raise RuntimeError("secret sk-abcdefghijklmnopqrstuvwx")
    monkeypatch.setattr(health, "CHECKS", (("Boom", boom), ("Stored data", health._stores)))
    first, second = health.run()
    assert first["status"] == "failed" and "sk-abc" not in json.dumps(first) and second["name"] == "Stored data"


def test_every_check_answers(monkeypatch):
    for check in health.run():
        assert check["status"] in ("ok", "warning", "failed"), check
        assert check["status"] == "ok" or check["advice"], check
