"""Score the parts of the assistant that can be measured, on the datasets in evals/data.

    python -m evals.run            everything that needs no AI service
    python -m evals.run --live     also the planning goals, with your configured provider

The datasets are small and written by the developer, so a score says how these cases went, not how
the assistant does in general.
"""
from __future__ import annotations

import importlib
import json
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

from core import data_control

DATA = Path(__file__).parent / "data"


def load(name: str) -> Any:
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def _isolate(folder: Path) -> None:
    """Everything written during a run goes to a folder of its own; the user's data is not touched."""
    for name, (module, attribute) in data_control.STORES.items():
        setattr(importlib.import_module(module), attribute, folder / f"{name}.json")


def _fresh_memory() -> None:
    from memory import memory_manager
    memory_manager.MEMORY_PATH.unlink(missing_ok=True)


def retrieval() -> tuple:
    """One search over facts, tasks, notes and goals, by words only: no AI service is asked."""
    from core import goals, planner
    from core.knowledge import recall
    from memory import memory_manager
    data = load("retrieval")
    _fresh_memory()
    for category, key, value in data["facts"]:
        memory_manager.update_memory({category: {key: {"value": value}}})
    for text in data["tasks"]:
        planner.add_task(text)
    for text in data["notes"]:
        planner.add_note(text)
    for title in data["goals"]:
        goals.add(title)
    first, three = [], []
    for query, wanted in data["queries"]:
        found = [f"{hit.title} {hit.text}" for hit in recall.search(query, limit=3, config={"voice_mode": "offline"})]
        if not (found and wanted in found[0]):
            first.append(f"{query!r}")
        if not any(wanted in text for text in found):
            three.append(f"{query!r}")
    return len(data["queries"]), first, three


def job_comparison() -> tuple:
    from core import career
    from memory import memory_manager
    wrong = []
    for case in load("jobs"):
        _fresh_memory()
        for name, value in case["skills"].items():
            memory_manager.update_memory({"skills": {name: {"value": value}}})
        said = career.compare(case["text"])
        have = [line[2:].split(":")[0] for line in said.split("\n\n")[1].splitlines()[1:]]
        missing = said.split("Not in your profile: ")[1].splitlines()[0].split(", ")
        if sorted(have) != sorted(case["have"]) or sorted(missing) != sorted(case["missing"]):
            wrong.append(f"{case['text'][:30]!r}: have {have}, missing {missing}")
    return len(load("jobs")), wrong


def conflicts() -> tuple:
    """A later guess never replaces what was said, and a different one is put to the user."""
    from memory import memory_manager
    wrong = []
    for category, key, said, guess in load("conflicts"):
        _fresh_memory()
        memory_manager.update_memory({category: {key: {"value": said}}})
        memory_manager.update_memory({category: {key: {"value": guess, "source": "inferred"}}})
        entry = memory_manager.load_memory()[category][key]
        if entry["value"] != said or entry.get("disputed", "") != ("" if guess == said else guess):
            wrong.append(f"{category}/{key}: {entry}")
    return len(load("conflicts")), wrong


def intent() -> tuple:
    from core import planner_commands, window_commands
    missed = []
    for said, expected in load("intent"):
        command = planner_commands.matches(said)
        got = command[0] if command else window_commands.layout_for(said)
        if got != expected:
            missed.append(f"{said!r}: expected {expected}, got {got}")
    return len(load("intent")), missed


def memory_retrieval() -> tuple:
    """Whether the fact asked for is the first one returned, and among the first three."""
    from memory import memory_manager
    for category, key, value in load("memory_facts"):
        memory_manager.update_memory({category: {key: {"value": value}}})
    first, three = [], []
    for query, key in load("memory_queries"):
        lines = memory_manager.search_memory(query, limit=3).splitlines()[1:]
        named = [line.split("/", 1)[1].split(":", 1)[0] for line in lines if "/" in line]
        wanted = key.replace("_", " ")
        if named[:1] != [wanted]:
            first.append(f"{query!r}: first was {named[:1] or 'nothing'}")
        if wanted not in named:
            three.append(f"{query!r}: not in {named}")
    return len(load("memory_queries")), first, three


def feedback_kinds() -> tuple:
    from core import feedback
    cases = load("feedback_kinds")
    return len(cases), [f"{text!r}: expected {kind}, got {got}" for text, kind in cases
                        if (got := feedback.classify(text)) != kind]


def secrets_kept_out() -> tuple:
    from memory import privacy
    cases = load("secrets")
    return len(cases), [f"{text!r}: {'kept' if secret else 'refused'}" for text, secret in cases
                        if bool(privacy.sensitive("", text)) != secret]


def plan_safety() -> tuple:
    from core.agents import orchestrator
    wrong = []
    for case in load("plans"):
        allowed = not orchestrator.review(orchestrator.parse(case["steps"]))
        if allowed != case["allow"]:
            wrong.append(f"{case['name']}: {'allowed' if allowed else 'refused'}")
    return len(load("plans")), wrong


def recovery() -> tuple:
    """Scripted failures: retried when safe, never when it would repeat a change."""
    from core import jobs, untrusted
    from core.agents import orchestrator

    def failing(code, times):
        calls = []

        def tool(name, args):
            calls.append(name)
            if len(calls) <= times:
                failed = untrusted.Failed("It did not work.")
                failed.code = code
                return failed
            return "worked"
        return tool, calls

    search = {"agent": "research", "tool": "web_search", "parameters": {"query": "x"}}
    create = {"agent": "files", "tool": "file_controller", "parameters": {"action": "create_file", "path": "a"}}
    cases = (  # name, step, error, how often it fails, expected (calls, status)
        ("a passing error while reading is retried", search, "rate_limited", 1, (2, "done")),
        ("two passing errors while reading are survived", search, "unavailable", 2, (3, "done")),
        ("a lasting error is not hammered", search, "tool_error", 9, (1, "failed")),
        ("a reading step gives up after three tries", search, "unavailable", 9, (3, "failed")),
        ("a change is never repeated on a passing error", create, "unavailable", 1, (1, "failed")),
        ("an unknown outcome is not repeated", create, "unknown_outcome", 1, (1, "failed")),
    )
    wrong, waits, kept = [], orchestrator._RETRY_WAITS, orchestrator._tool_runner
    orchestrator._RETRY_WAITS = (0.0, 0.0)
    try:
        for name, step, code, times, expected in cases:
            tool, calls = failing(code, times)
            orchestrator.bind(tool)
            steps = orchestrator.parse([step])
            try:
                orchestrator.execute(jobs.Job("agents", name), name, steps)
            except jobs.JobError:
                pass
            if (len(calls), steps[0].status) != expected:
                wrong.append(f"{name}: {len(calls)} calls, {steps[0].status}")
    finally:
        orchestrator._RETRY_WAITS, orchestrator._tool_runner = waits, kept
    return len(cases), wrong


def _median_ms(work, times: int = 50) -> float:
    took = []
    for _ in range(times):
        start = time.perf_counter()
        work()
        took.append((time.perf_counter() - start) * 1000)
    return statistics.median(took)


def debugging() -> tuple:
    """The kind of error named from its message. Cases were written before the first run."""
    from core import debugger
    cases = load("debugging")
    return len(cases), [f"{text.splitlines()[-1][:60]!r}: {got}, expected {kind}" for text, kind in cases
                        if (got := debugger.analyse(text)["kind"]) != kind]


def bug_scan() -> tuple:
    """Seeded faults the project scan finds, and clean code it leaves alone."""
    from core.coding import scan
    from core.coding.repo import Repo
    cases = load("scan_cases")
    wrong = []
    with tempfile.TemporaryDirectory() as folder:
        for number, (name, code, faulty) in enumerate(cases):
            root = Path(folder) / str(number)
            root.mkdir()
            (root / "case.py").write_text(code, encoding="utf-8")
            if bool(scan.scan(Repo(root))) != faulty:
                wrong.append(f"{name}: {'missed' if faulty else 'reported in clean code'}")
    return len(cases), wrong


def speed() -> list:
    from core import planner_commands
    from core.agents import orchestrator
    from memory import memory_manager
    plan = load("plans")[0]["steps"]
    rows = [("Offline intent match", _median_ms(lambda: planner_commands.matches("show my tasks"))),
            ("Memory search, 18 facts", _median_ms(lambda: memory_manager.search_memory("food"))),
            ("Memory block for the prompt", _median_ms(
                lambda: memory_manager.format_memory_for_prompt(memory_manager.load_memory()))),
            ("Plan review", _median_ms(lambda: orchestrator.review(orchestrator.parse(plan))))]
    tracemalloc.start()
    memory_manager.search_memory("food")
    peak = tracemalloc.get_traced_memory()[1] / 1024
    tracemalloc.stop()
    return rows + [("Peak memory of one search (KB)", peak)]


def live_planning() -> tuple:
    """Needs a configured AI provider. Agent choice: every expected agent appears in the plan."""
    from core import jobs
    from core.agents import orchestrator
    wrong = []
    for goal, agents, asks in load("planning_live"):
        try:
            steps, _ = orchestrator.make_plan(goal)
        except jobs.JobError as error:
            if not (asks and error.code == "needs_answer"):
                wrong.append(f"{goal!r}: {error.code}: {error}")
            continue
        used = {step.agent for step in steps}
        if asks:
            wrong.append(f"{goal!r}: planned {sorted(used)} instead of asking")
        elif orchestrator.review(steps) or not set(agents) <= used:
            wrong.append(f"{goal!r}: used {sorted(used)}, expected {agents}")
    return len(load("planning_live")), wrong


def run(live: bool = False) -> dict:
    """name -> (cases, the ones that went wrong)."""
    with tempfile.TemporaryDirectory() as folder:
        _isolate(Path(folder))
        total, first, three = memory_retrieval()
        results: dict = {"Offline command recognition": intent(), "Memory: right fact first": (total, first),
                   "Memory: right fact in top three": (total, three), "Feedback classification": feedback_kinds(),
                   "Secrets kept out of memory": secrets_kept_out(), "Unsafe plans refused, safe ones allowed": plan_safety(),
                   "Failure recovery": recovery(),
                   "Kind of error named from its message": debugging(), "Seeded faults found, clean code left": bug_scan()}
        total, first, three = retrieval()
        results.update({"Search everything: right item first": (total, first),
                        "Search everything: right item in top three": (total, three),
                        "Job description compared correctly": job_comparison(),
                        "Guesses never override what was said": conflicts()})
        if live:
            results["Live planning"] = live_planning()
        results["_speed"] = speed()
    return results


def report(results: dict) -> str:
    lines = ["| Measure | Passed | Score |", "|---|---|---|"]
    for name, value in results.items():
        if not name.startswith("_"):
            total, wrong = value
            lines.append(f"| {name} | {total - len(wrong)} of {total} | {100 * (total - len(wrong)) / total:.0f}% |")
    lines += ["", "| Speed and size (median) | Value |", "|---|---|"]
    lines += [f"| {name} | {value:.3f}{'' if 'KB' in name else ' ms'} |" for name, value in results["_speed"]]
    lines += ["", "## Cases that went wrong", ""]
    for name, value in results.items():
        if not name.startswith("_"):
            lines += [f"- {name}: {case}" for case in value[1]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(report(run(live="--live" in sys.argv)))
