"""Retrying a task that failed, and saving what happened as a report."""
import pytest

from core import jobs, task_report
from core.jobs import JobError


@pytest.fixture
def manager(tmp_path):
    found = jobs.JobManager(tmp_path / "jobs.json")
    yield found
    found.shutdown(2)


def finished(manager, work, title="Look into it"):
    job = manager.start("research", title, work)
    assert job.ended.wait(5)
    return job


def test_a_failed_task_is_run_again_and_counted(manager):
    calls = []

    def work(job):
        calls.append(1)
        if len(calls) == 1:
            raise JobError("The network was down.", "offline")
        return "Found it."

    first = finished(manager, work)
    second = manager.retry(first.id)
    assert second.ended.wait(5) and second.state == jobs.DONE
    assert second.data["attempt"] == 2 and second.title == first.title


def test_only_a_failed_or_cancelled_task_can_be_retried(manager):
    done = finished(manager, lambda job: "ok")
    for job_id in (done.id, "nothing"):
        with pytest.raises(JobError):
            manager.retry(job_id)


def test_the_report_says_what_happened_and_claims_no_more(manager):
    def work(job):
        job.progress("Reading sources")
        job.data["steps"] = [{"id": "s1", "agent": "research", "tool": "web_search", "status": "failed",
                              "error": {"message": "No network"}}]
        raise JobError("The network was down.", "offline")

    said = task_report.markdown(finished(manager, work))
    assert "Status: failed" in said and "Reading sources" in said and "No network" in said
    assert "The network was down." in said and "Result" not in said


def test_an_unfinished_plan_is_continued_rather_than_started_over(manager, monkeypatch):
    from core.agents import checkpoint
    from core.workflows import run

    def work(job):
        job.data["run"] = "abc"
        raise JobError("Stopped part-way.", "x")

    failed = finished(manager, work)
    monkeypatch.setattr(jobs, "_manager", manager)
    monkeypatch.setattr(checkpoint, "load", lambda run_id: {"goal": "g"} if run_id == "abc" else None)
    monkeypatch.setattr(run, "resume", lambda run_id: f"resumed {run_id}")
    assert task_report.retry(failed.id) == "resumed abc"
