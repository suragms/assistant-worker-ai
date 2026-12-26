"""Crash records, clean shutdown, the health report and what an export may contain."""
import logging
import threading
import time

import pytest

from core import diagnostics, jobs


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(diagnostics, "DATA_DIR", tmp_path)
    return tmp_path


def test_an_error_on_a_background_thread_reaches_the_log(logs, caplog, monkeypatch):
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    diagnostics.watch_for_crashes(logs)
    with caplog.at_level(logging.CRITICAL):
        thread = threading.Thread(target=lambda: 1 / 0, name="worker-x")
        thread.start()
        thread.join()
    assert "worker-x" in caplog.text and "ZeroDivisionError" in caplog.text


def test_a_run_that_did_not_end_cleanly_is_noticed(logs):
    assert diagnostics.begin_session(logs) is False
    assert diagnostics.begin_session(logs) is True, "the last one never ended"
    diagnostics.end_session(logs)
    assert diagnostics.begin_session(logs) is False


def test_shutting_down_stops_work_and_lets_a_step_finish_recording(monkeypatch):
    manager, wrote = jobs.JobManager(), []

    def work(job):
        while not job.cancelled():
            time.sleep(.01)
        time.sleep(.1)  # the step in hand finishes
        wrote.append("recorded")
        job.check()

    job = manager.start("x", "Long", work)
    assert manager.shutdown(timeout=5) == 0
    assert wrote == ["recorded"] and job.state == "cancelled"
    with pytest.raises(jobs.JobError):
        manager.start("x", "Another", work)


def test_shutting_down_does_not_wait_forever():
    manager, release = jobs.JobManager(), threading.Event()
    manager.start("x", "Stuck", lambda job: release.wait(30))
    started = time.monotonic()
    assert manager.shutdown(timeout=.2) == 1 and time.monotonic() - started < 2
    release.set()


def test_timings_are_summarised():
    diagnostics.TIMINGS.clear()
    for took in (10, 20, 30, 1000):
        diagnostics.record("web_search", took)
    name, count, median, slowest = diagnostics.timings()[0]
    assert (name, count, median, slowest) == ("web_search", 4, 25, 1000)


def test_a_tool_call_through_the_gate_is_timed(monkeypatch):
    from core import legacy_policy
    diagnostics.TIMINGS.clear()
    legacy_policy.guarded_call("projects", {"action": "list"}, lambda: "ok")
    assert [row[0] for row in diagnostics.timings()] == ["projects"]


def test_the_report_covers_each_area_and_survives_a_broken_one(logs, monkeypatch):
    (logs / "planner.json").write_text("{}", encoding="utf-8")
    (logs / "research.json").write_text("not json", encoding="utf-8")
    monkeypatch.setattr(diagnostics, "_integrations", lambda: 1 / 0)
    text = diagnostics.report()
    for title in ("Application", "Resources", "AI provider", "Connected services", "Stored data",
                  "Background work", "Tool timings", "Recent problems"):
        assert f"## {title}" in text
    assert "planner.json: fine" in text and "research.json: damaged" in text
    assert "Could not be read (ZeroDivisionError)" in text


def test_an_export_leaves_out_what_identifies_the_user(logs, tmp_path, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("C:/Users/Dana Smith")))
    monkeypatch.setattr("getpass.getuser", lambda: "Dana Smith")
    (logs / "assistant_worker.log").write_text(
        "2026-01-01 INFO x: hello\n"
        "2026-01-01 ERROR x: C:\\Users\\Dana Smith\\plans.txt for dana@example.com token=abcdef123456 "
        "at 192.168.1.20 sk-proj-abcdefghij0123456789\n", encoding="utf-8")
    jobs_manager = jobs.JobManager()
    jobs_manager.start("research", "Divorce lawyers near me", lambda job: "done").ended.wait(5)
    monkeypatch.setattr(jobs, "get_manager", lambda: jobs_manager)
    target = diagnostics.export(tmp_path / "out.txt")
    text = target.read_text(encoding="utf-8")
    for private in ("Dana", "dana@example.com", "abcdef123456", "192.168.1.20", "sk-proj", "Divorce", "hello"):
        assert private not in text, private
    assert "plans.txt" in text and "research: done" in text
