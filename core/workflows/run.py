"""Run a saved workflow as a background job, and keep a record of how it went."""
from __future__ import annotations

import copy
import re
from datetime import datetime

from core import jobs, notifications
from core.agents import checkpoint, orchestrator
from core.llm_task import Cancelled
from core.workflows import store

_INPUT = re.compile(r"(?<!\{)\{([a-z_]+)\}(?!\})")


def inputs_needed(workflow: dict) -> list:
    found = []
    for step in workflow["steps"]:
        for value in [step["purpose"], *step["parameters"].values()]:
            if isinstance(value, str):
                found += _INPUT.findall(value)
    return sorted(set(found))


def filled(workflow: dict, inputs: dict) -> list:
    given = {**workflow.get("inputs", {}), **{k: v for k, v in (inputs or {}).items() if str(v).strip()}}
    missing = [name for name in inputs_needed(workflow) if name not in given]
    if missing:
        raise store.WorkflowError(f"Say what to use for: {', '.join(missing)}.")

    def put(value):
        return _INPUT.sub(lambda m: str(given.get(m[1], m[0])), value) if isinstance(value, str) else value

    steps = copy.deepcopy(workflow["steps"])
    for step in steps:
        step["purpose"] = put(step["purpose"])
        # Only free text takes what was typed: never a path or an operation.
        step["parameters"] = {k: put(v) if k in orchestrator._TEXT_FIELDS else v for k, v in step["parameters"].items()}
    return store.checked_steps(steps)


def resume(run_id: str):
    """Do what is left of a run that did not finish. Returns the job."""
    saved = checkpoint.load(run_id)
    if saved is None:
        raise jobs.JobError("There is nothing unfinished under that id.", "not_found")
    if any(job.data.get("run") == run_id for job in jobs.get_manager().running()):
        raise jobs.JobError("It is running already.", "busy")
    steps = orchestrator.restored(checkpoint.restore(run_id))
    goal = saved["goal"]
    return jobs.start("workflow", goal, lambda job: orchestrator.execute(job, goal, steps, run_id))


def start(name: str, inputs: dict | None = None, trigger: str = "asked"):
    """Returns the job. The workflow is checked again: a stored file is not trusted to still follow the rules."""
    workflow = store.find(name)
    steps = orchestrator.parse(filled(workflow, inputs or {}))
    title = workflow["name"]

    def work(job):
        state, problem = "done", ""
        started = datetime.now().isoformat(timespec="seconds")
        try:
            return orchestrator.execute(job, title, steps)
        except Cancelled:
            state = "cancelled"
            raise
        except Exception as error:
            state, problem = "failed", str(error)
            raise
        finally:
            done = [s for s in job.data.get("steps", []) if s["status"] != "waiting"]
            unfinished = [s for s in done if s["status"] != "done"]
            if state == "done" and unfinished:
                state = "partly done"
            store.record_run({"name": title, "at": started, "trigger": trigger, "state": state,
                              "steps": [f"{s['id']} {s['tool']}: {s['status']}" for s in done]})
            if state in ("failed", "partly done"):
                why = problem or unfinished[0]["error"]["message"]
                notifications.notify(f"“{title}” {'failed' if state == 'failed' else 'did not finish'}", why[:200],
                                     key=f"workflow:{title}:{started}")

    return jobs.start("workflow", title, work)
