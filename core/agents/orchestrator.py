"""Plan a goal into steps, check the plan, run it step by step, and say what happened to each.

The model writes the plan; this module decides what may run. A step must name a tool its agent
is allowed. What an earlier step found may only fill text such as a note or a question, never a
path, address, command or choice of operation, so a web page cannot steer what is done.
Anything that asks on screen waits there for the user. A step that only reads is tried again
when the trouble looks passing; a run that does not finish is kept, so the rest can be done later.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Callable

from core import approvals, confirm, feedback, llm_task, observe, untrusted
from core.agents import checkpoint, registry
from core.coding.repo import CodeError
from core.jobs import JobError
from core.llm_task import Cancelled
from core.providers.base import ProviderError

MAX_STEPS = 8
_RETRY_WAITS = (3.0, 15.0)  # seconds before a reading step is tried again
_PASSING = {"unavailable", "rate_limited", "provider_network", "provider_timeout", "provider_server",
            "provider_rate_limit"}
ANSWER_SECONDS = 180.0
_TEXT_FIELDS = {"content", "text", "query", "question", "instruction", "message", "body", "description", "notes",
                "subject", "title"}
# These read their text as what to do, so nothing an earlier step found may be put into it.
_NO_REFERENCES = {"computer_settings", "desktop_agent", "desktop_control", "open_app", "browser_control", "coding"}
# What these find is the user's own. It may not go into anything that sends its text out to search.
_PRIVATE = {"personal", "services", "productivity", "briefing", "documents", "recall", "projects", "email_draft",
            "calendar_events", "planner", "decisions", "file_controller", "file_processor", "coding", "desktop_agent"}
_SEARCHES = {"web_search", "research", "weather_report"}
_REFERENCE = re.compile(r"\{\{\s*(s\d+)\s*\}\}")
_FAILED = re.compile(r"^(Tool '.+' failed|Action '.+' is not available|Stopped\b|Not done:|Unknown action)")

_tool_runner: Callable | None = None


def bind(run_tool: Callable[[str, dict], str]) -> None:
    """The app hands over its way of running a tool, gate included."""
    global _tool_runner
    _tool_runner = run_tool


def run_tool(name: str, parameters: dict) -> str:
    if _tool_runner is None:
        from core.action_loader import discover_actions
        from core.paths import resource_path
        actions = discover_actions(actions_dir=resource_path("actions"), lazy=True)
        bind(lambda tool, args: actions.run(tool, args))
    return _tool_runner(name, parameters)


@dataclass
class Step:
    id: str
    agent: str
    tool: str
    parameters: dict
    purpose: str = ""
    needs: list = field(default_factory=list)
    status: str = "waiting"  # running, done, failed, declined, skipped
    output: str = ""
    error: dict | None = None

    def fail(self, status: str, code: str, message: str) -> None:
        self.status, self.error = status, {"code": code, "message": message[:500]}


def make_plan(goal: str, cancelled=lambda: False) -> tuple:
    """(steps, who planned). The planning agent's work."""
    reply, by = llm_task.ask_json(
        "You plan work for specialist agents. Use as few steps and agents as will do the job; one is often enough.\n\n"
        f"{registry.describe()}\n\n"
        "A step is {\"id\": \"s1\", \"agent\": \"files\", \"tool\": \"file_controller\", \"parameters\": {\"action\": "
        "\"list\", \"path\": \"downloads\"}, \"purpose\": \"why\", \"needs\": []}. The tool \"write\" composes text from "
        "earlier results: {\"instruction\": \"...\"}; \"recall\" takes {\"query\": \"...\"}. To use an earlier result in "
        f"a text parameter write {{{{s1}}}}. At most {MAX_STEPS} steps. If the goal cannot be done with these tools, "
        "give an empty list and say why in \"reason\". If the goal does not say enough to plan it (which project, "
        "which file, for whom) and it cannot be worked out, give an empty list and ask one short question in "
        "\"question\". To make a presentation, write the outline (# title, ## per slide, - points) and save it with "
        "the planning agent: documents {\"action\": \"present\", \"title\": \"...\", \"content\": \"{{s1}}\"}.\n\n"
        f"{_about_user()}{_accounts()}"
        f"Goal: {goal}\n\nReturn {{\"steps\": [...], \"reason\": \"\", \"question\": \"\"}}.", cancelled=cancelled)
    if not isinstance(reply, dict) or not isinstance(reply.get("steps"), list):
        raise JobError("The planner did not give a plan.", "no_plan")
    if not reply["steps"] and str(reply.get("question") or "").strip():
        raise JobError(" ".join(str(reply["question"]).split())[:300], "needs_answer")
    if not reply["steps"]:
        raise JobError(str(reply.get("reason") or "There is no way to do this with the tools here."), "not_possible")
    return parse(reply["steps"]), by


def _about_user() -> str:
    """The projects, newest first, so "my latest project" can be worked out; and approved preferences."""
    from core.knowledge import projects
    listed = "\n".join(f"{p['name']}: {p['folder'] or 'no folder'}" for p in projects.all_projects()[:8])
    parts = [untrusted.wrap(listed, "the user's project list, most recently used first")] if listed else []
    wanted = feedback.for_prompt()
    return "".join(f"{part}\n\n" for part in [*parts, *([wanted] if wanted else [])])


def _accounts() -> str:
    from core.integrations import manager
    return ("The tool \"services\" takes {\"service\": id, \"action\": operation, ...values}. An id of a message, "
            "event or file must be one the goal names, not one from an earlier step. Operations now:\n"
            f"{manager.describe()}\n\n")


def parse(raw: list) -> list:
    steps = []
    if len(raw) > MAX_STEPS:
        raise JobError(f"The plan has more than {MAX_STEPS} steps. Ask for less at once.", "too_long")
    for number, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise JobError("A step of the plan was not understood.", "bad_plan")
        parameters = item.get("parameters")
        steps.append(Step(f"s{number}" if not item.get("id") else str(item["id"]), str(item.get("agent") or ""),
                          str(item.get("tool") or ""), dict(parameters) if isinstance(parameters, dict) else {},
                          " ".join(str(item.get("purpose") or "").split())[:200],
                          [str(n) for n in item.get("needs") or []]))
    return steps


def restored(saved: list) -> list:
    """Steps of a saved run, with what became of each."""
    steps = parse(saved)
    for step, kept in zip(steps, saved):
        step.status, step.output, step.error = (kept.get("status") or "waiting", kept.get("output") or "",
                                                kept.get("error"))
    return steps


def review(steps: list) -> list:
    """The security agent's work: every reason this plan may not run. Nothing is approved here."""
    problems, seen, private = [], set(), set()
    for step in steps:
        used = set(_REFERENCE.findall(json.dumps(step.parameters, default=str)))
        if step.tool in _SEARCHES and used & private:
            problems.append(f"{step.id}: your own data may not go into a web search")
        # "write" is given every earlier result, whether or not it names one.
        if step.tool in _PRIVATE or used & private or step.tool == "write" and private:
            private.add(step.id)
        if step.id in seen or not re.fullmatch(r"s\d+", step.id):
            problems.append(f"{step.id}: step ids must be s1, s2 and so on, each once")
        if not registry.may(step.agent, step.tool, step.parameters):
            what = f"{step.tool} {registry.operation(step.tool, step.parameters)}".strip()
            problems.append(f"{step.id}: the {step.agent or 'unnamed'} agent may not use {what}")
        for key, value in step.parameters.items():
            references = _REFERENCE.findall(json.dumps(value, default=str))
            if references and (key not in _TEXT_FIELDS or step.tool in _NO_REFERENCES):
                problems.append(f"{step.id}: an earlier result may not decide “{key}”")
            unknown = [r for r in references if r not in seen]
            if unknown:
                problems.append(f"{step.id}: uses {', '.join(unknown)} before it has run")
        if any(n not in seen for n in step.needs):
            problems.append(f"{step.id}: needs a step that does not come before it")
        seen.add(step.id)
    return problems


def _filled(parameters: dict, results: dict) -> tuple:
    """(parameters with earlier results put into the text fields, ids used)."""
    used = []

    def put(match):
        used.append(match[1])
        return results.get(match[1], "")[:4000]

    return {k: _REFERENCE.sub(put, v) if k in _TEXT_FIELDS and isinstance(v, str) else v
            for k, v in parameters.items()}, used


def _wait_for_user(job, said: str) -> tuple:
    """(allowed, result) for a tool that put a question on screen."""
    done, allowed, outcome = threading.Event(), threading.Event(), {}
    key = confirm.follow(lambda result: (outcome.update(result=result), done.set()), done.set, allowed.set)
    if not key:
        return False, "The question was answered before it could be followed; check the activity log."
    job.waiting(True)
    try:
        waited = 0.0
        while not done.wait(0.1):
            waited += 0 if allowed.is_set() else 0.1  # once allowed, it may take as long as it takes
            if job.cancelled() or waited > ANSWER_SECONDS:
                confirm.withdraw(key)
                job.check()
                return False, "Nobody answered the question on screen."
    finally:
        job.waiting(False)
    return ("result" in outcome), outcome.get("result", "It was not allowed.")


def _direct(job, step: Step, results: dict, goal: str) -> str | None:
    """Work that runs inside this job: None when the step is an ordinary tool."""
    if step.tool == "write":
        material = "\n\n".join(untrusted.wrap(f"{key}: {text[:6000]}", "an earlier step") for key, text in results.items())
        instruction = str(step.parameters.get("instruction") or step.purpose or "Write up the results.")
        return llm_task.ask(f"{material}\n\nThe user's goal: {goal}\n{instruction}\nClaim nothing the results do not show.",
                            cancelled=job.cancelled).text
    if step.tool == "recall":
        from core.knowledge import recall
        return recall.answer(str(step.parameters.get("query") or goal))
    if step.tool == "briefing":
        from core.workflows import builtin
        return builtin.daily_briefing()
    if step.tool == "productivity" and registry.operation("productivity", step.parameters) in ("inbox", "meetings"):
        from core import productivity  # inside this job: it must not wait for a job of its own
        if registry.operation("productivity", step.parameters) == "inbox":
            return productivity.inbox_review(job, str(step.parameters.get("query") or goal))
        return productivity.meeting_prep(job)
    if step.tool == "organize_downloads":
        from core.workflows import builtin
        return builtin.organize_downloads(job)
    if step.tool == "approval":
        message = str(step.parameters.get("message") or step.purpose or "Continue?")[:1000]
        job.waiting(True)
        try:
            allowed = approvals.ask_and_wait("Continue the task", f"{goal}\n{message}", cancelled=job.cancelled)
        finally:
            job.waiting(False)
        job.check()
        if not allowed:
            raise JobError("It was not allowed on screen.", "declined")
        return "Allowed on screen."
    if step.tool == "system_status":
        from actions.system_monitor import get_system_status
        return json.dumps(get_system_status())
    if step.tool == "research" and registry.operation("research", step.parameters) == "start":
        from core.research import engine
        return engine.research(step.parameters.get("question") or goal, job)["report"]
    if step.tool == "coding" and registry.operation("coding", step.parameters) == "task":
        from actions.coding import _repo
        from core.coding import engine
        outcome = engine.run(job, _repo(step.parameters), str(step.parameters.get("text") or goal))
        if job.data.get("tests") == "FAILED":
            raise JobError(outcome, "tests_failed")
        return outcome
    return None


def _run_step(job, step: Step, parameters: dict, results: dict, goal: str) -> None:
    try:
        direct = _direct(job, step, results, goal)
        if direct is not None:
            if direct.strip():
                step.status, step.output = "done", direct
            else:
                step.fail("failed", "no_result", "It brought back nothing.")
            return
        said = run_tool(step.tool, parameters)
        if said.startswith("[CONFIRMATION_PENDING]"):
            allowed, said = _wait_for_user(job, said)
            if not allowed:
                step.fail("declined", "declined", said)
                return
        if said.startswith("A confirmation is already waiting"):
            step.fail("failed", "busy", said)
        elif isinstance(said, untrusted.Failed) or _FAILED.match(said):
            step.fail("failed", getattr(said, "code", "tool_error"), said)
        elif not said.strip():
            step.fail("failed", "no_result", "It brought back nothing.")
        else:
            step.status, step.output = "done", said
    except Cancelled:
        raise
    except (JobError, CodeError) as error:
        step.fail("declined" if getattr(error, "code", "") == "declined" else "failed",
                  getattr(error, "code", "tool_error"), str(error))
    except ProviderError as error:
        step.fail("failed", f"provider_{error.kind}", str(error))
    except Exception as error:  # one agent's failure must not take the others' results with it
        step.fail("failed", "error", f"Internal problem ({type(error).__name__}).")


def _attempt(job, step: Step, parameters: dict, results: dict, goal: str) -> None:
    """The step, tried again when it only reads and the trouble looks passing."""
    for tries, wait in enumerate((*_RETRY_WAITS, None), 1):
        step.status, step.error, step.output = "running", None, ""
        _run_step(job, step, parameters, results, goal)
        if (step.status != "failed" or wait is None or (step.error or {}).get("code") not in _PASSING
                or not registry.read_only(step.tool, step.parameters)):
            return tries
        job.progress(f"{step.error['message']} Trying again in {wait:g} seconds.")
        job.stop.wait(wait)
        job.check()


def execute(job, goal: str, steps: list, run_id: str | None = None) -> str:
    """Run a reviewed plan, or the rest of one. Returns the report; the structured steps are
    left on the job."""
    problems = review(steps)
    if problems:
        raise JobError("The plan was not run: " + "; ".join(problems[:6]), "not_allowed")
    results: dict = {s.id: s.output for s in steps if s.status == "done"}
    by_id = {s.id: s for s in steps}
    run_id = run_id or job.id
    job.data["run"], job.pausable = run_id, True

    def publish():
        job.data["steps"] = [asdict(s) for s in steps]
        checkpoint.save(run_id, goal, steps)

    publish()
    stopped = ""  # an approval not given stops everything after it
    for number, step in enumerate(steps, 1):
        job.hold()
        if step.status == "done" or (step.error or {}).get("code") == "unknown_outcome":
            continue  # done before, or not safe to do again
        needed = set(step.needs) | set(_REFERENCE.findall(json.dumps(step.parameters, default=str)))
        broken = [n for n in needed if by_id[n].status != "done"]
        if stopped:
            step.fail("skipped", "not_approved", f"{stopped} was not approved.")
        elif broken:
            step.fail("skipped", "earlier_step", f"It needs {', '.join(broken)}, which did not finish.")
        else:
            step.status = "running"
            publish()
            job.progress(f"Step {number} of {len(steps)}, {step.agent} agent: {step.purpose or step.tool}")
            parameters, _ = _filled(step.parameters, results)
            started = time.monotonic()
            with observe.in_plan():
                tries = _attempt(job, step, parameters, results, goal)
            observe.record(run=goal if job.kind == "workflow" else "plan", agent=step.agent, tool=step.tool,
                           operation=str(registry.operation(step.tool, step.parameters) or ""), status=step.status,
                           code=(step.error or {}).get("code", ""), seconds=time.monotonic() - started, tries=tries)
            if step.status in ("done", "failed"):
                feedback.outcome(step.agent, step.status == "done")
            if step.status == "done":
                results[step.id] = step.output
            elif step.tool == "approval":
                stopped = step.id
        publish()

    done = sum(s.status == "done" for s in steps)
    if done == len(steps):
        checkpoint.forget(run_id)
    lines = [f"# {goal}", f"{done} of {len(steps)} steps finished.", ""]
    for step in steps:
        lines.append(f"## {step.id} — {step.agent}: {step.purpose or step.tool}\n{step.status.capitalize()}"
                     + (f": {step.error['message']}" if step.error else "") + (f"\n\n{step.output[:3000]}" if step.output else ""))
    job.data["report"] = "\n\n".join(lines)
    if not done:
        raise JobError("No step finished. " + (steps[0].error or {}).get("message", ""), "all_failed")
    last = next(s for s in reversed(steps) if s.status == "done")
    unfinished = "; ".join(f"{s.id} {s.status}: {s.error['message']}" for s in steps if s.status != "done")
    return f"{done} of {len(steps)} steps finished." + (f" Not done: {unfinished}." if unfinished else "") \
        + f"\n{last.output[:1500]}"


def goal_check(goal: str, result: str, cancelled) -> str:
    """One more question to the model: does the result do what was asked? "" when it cannot say."""
    try:
        reply, _ = llm_task.ask_json(
            f"{untrusted.wrap(result[:8000], 'the result of the work')}\n\nThe user's goal: {goal}\nDoes the result "
            'achieve the goal? Return {"met": "yes", "partly" or "no", "missing": "one sentence, empty if nothing"}.',
            cancelled=cancelled)
        met = str(reply.get("met", "")).lower()
        missing = " ".join(str(reply.get("missing") or "").split())[:300]
    except (ProviderError, AttributeError):
        return ""
    if met not in ("yes", "partly", "no"):
        return ""
    return f"Goal met: {met} (the AI's own judgement, not a test)." + (f" Missing: {missing}" if missing else "")


def run(job, goal: str) -> str:
    job.progress("Planning")
    steps, _ = make_plan(goal, job.cancelled)
    said = execute(job, goal, steps)
    job.progress("Checking the result against the goal")
    verdict = goal_check(goal, job.data.get("report", ""), job.cancelled)
    if verdict:
        job.data["report"] += f"\n\n## Check against your goal\n{verdict}"
        said += f"\n{verdict}"
    return said
