"""One background task as a report: only what was recorded about it."""
from __future__ import annotations


def markdown(job) -> str:
    out = [f"# {job.title}", f"- Status: {job.state}", f"- Kind: {job.kind}", f"- Started: {job.created}",
           f"- Finished: {job.finished or 'not yet'}"]
    if job.data.get("attempt", 1) > 1:
        out.append(f"- Attempt: {job.data['attempt']}")
    if job.steps:
        out += ["", "## Progress", *(f"- {at[11:19]} {what}" for at, what in job.steps)]
    if steps := job.data.get("steps"):
        out += ["", "## Steps", *(f"- {s['id']} {s['agent']}, {s['tool']}: {s['status']}"
                                  + (f" ({s['error']['message']})" if s.get("error") else "") for s in steps)]
    if job.error:
        out += ["", "## Error", job.error["message"]]
    body = str(job.data.get("report") or job.result or "")
    if body and job.state == "done":
        out += ["", "## Result", body]
    return "\n".join(out) + "\n"


def retry(job_id: str):
    """What is left of a plan when that was kept, else the whole task again."""
    from core import jobs
    from core.agents import checkpoint
    from core.workflows import run
    manager = jobs.get_manager()
    job = manager.get(job_id)
    saved = job.data.get("run") if job and job.state in (jobs.FAILED, jobs.CANCELLED) else None
    if saved and checkpoint.load(saved):
        return run.resume(saved)
    return manager.retry(job_id)
