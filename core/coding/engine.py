"""INSPECT, PLAN, MODIFY, TEST, REVIEW, REPORT.

Nothing is written before the diff has been allowed on screen, and no test is run without a
second yes, because running tests runs the project's code. The report says what really
happened, including a failing or skipped test.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time

from core import approvals, llm_task, untrusted
from core.coding import changes, git
from core.coding.repo import CodeError, Repo
from core.jobs import JobError
from core.providers.base import ProviderError

TEST_TIMEOUT = 600
FIX_ROUNDS = 2
CONTEXT_CHARS = 60_000
_PRIVATE_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", re.IGNORECASE)
_EDIT_FORM = ('Return {"plan": ["step"], "edits": [{"file": "relative/path", "find": "exact text now in the file, '
              'occurring once", "replace": "new text"}, {"file": "new/file", "content": "whole new file"}], '
              '"explanation": "what and why"}. Keep changes as small as the task needs. Add or update tests where the '
              "project has them. Never put passwords or keys in a file.")

_applied: dict = {}  # folder -> the last proposal written, for undo


def last_change(repo: Repo):
    return _applied.get(str(repo.root))


def _material(repo: Repo, names: list) -> str:
    parts, used = [], 0
    for name in names:
        try:
            text = repo.read(name)
        except (CodeError, OSError):
            continue
        if used + len(text) > CONTEXT_CHARS:
            continue
        used += len(text)
        parts.append(untrusted.wrap(f"File: {name}\n{text}", "a file in the project"))
    return "\n\n".join(parts)


def inspect(repo: Repo, task: str, cancelled=lambda: False) -> list:
    """The files worth reading for the task: by their words, then as the model asks."""
    names = repo.relevant(task, 8)
    listing = "\n".join(repo.files()[:600])
    try:
        reply, _ = llm_task.ask_json(
            f"{untrusted.wrap(listing, 'the file list')}\n\nTask: {task}\n\nWhich files must be read to do this "
            'well? Return {"files": ["..."]}, at most 8, only names from the list.', cancelled=cancelled)
        known = set(repo.files())
        wanted = [f for f in reply.get("files", []) if f in known]
    except (ProviderError, AttributeError, TypeError) as error:
        if isinstance(error, ProviderError) and error.kind == "setup":
            raise
        wanted = []
    return list(dict.fromkeys(wanted[:8] + names))[:12]


def _ask_for_change(repo: Repo, task: str, names: list, extra: str, cancelled) -> tuple:
    """(proposal, plan, explanation). One more try when an edit does not fit the files."""
    problem = ""
    for attempt in range(2):
        reply, by = llm_task.ask_json(
            f"{_material(repo, names)}\n\n{extra}\nTask: {task}\n{problem}\n{_EDIT_FORM}", cancelled=cancelled)
        if not isinstance(reply, dict):
            raise ProviderError("The model did not answer in the expected form.")
        try:
            proposal = changes.propose(repo, reply.get("edits"))
            return proposal, [str(s) for s in reply.get("plan") or []][:10], str(reply.get("explanation") or ""), by
        except CodeError as error:
            if attempt or not reply.get("edits"):
                raise JobError(f"{error} {reply.get('explanation') or ''}".strip(), "no_change") from None
            problem = f"Your last edits could not be used: {error}. Give corrected ones."
    raise JobError("No usable change was proposed.", "no_change")


def _approve_and_write(job, proposal, title: str, repo: Repo) -> None:
    note = ""
    if git.is_repository(repo.root):
        try:
            mine = sorted(set(git.changed_files(repo.root)) & set(proposal.paths))
            if mine:
                note = ("These files already have uncommitted changes of yours; only the lines shown are replaced: "
                        + ", ".join(mine) + "\n\n")
        except git.GitError:
            pass
    branch = _own_branch(repo, title)
    if branch:
        note = f"You are on the main branch, so a new branch “{branch}” is made first.\n\n{note}"
    job.progress("Waiting for you to allow the change")
    job.waiting(True)
    allowed = approvals.ask_and_wait(title, f"{repo.root}\n\n{note}{proposal.diff}", cancelled=job.cancelled)
    job.waiting(False)
    job.check()
    if not allowed:
        raise JobError("The change was not allowed, so nothing was written.", "declined")
    if branch:
        try:
            git.create_branch(repo.root, branch)  # uncommitted work comes along untouched
        except git.GitError as error:
            raise JobError(f"Could not make the branch {branch}, so nothing was written: {error}", "no_branch") from None
        job.progress(f"Made the branch {branch}")
    changes.apply(proposal)


def _own_branch(repo: Repo, title: str) -> str:
    """A new branch name when the change would otherwise land on the main branch, else ""."""
    if not git.is_repository(repo.root):
        return ""
    try:
        if git.branch(repo.root) != git.default_branch(repo.root):
            return ""
        taken = set(git.git(repo.root, "branch", "--format=%(refname:short)", check=False).split())
    except git.GitError:
        return ""
    words = re.findall(r"[a-z0-9]+", title.split(":", 1)[-1].lower())[:6]
    base = "assistant/" + ("-".join(words)[:40] or "change")
    return next(n for n in (base, *(f"{base}-{i}" for i in range(2, 100))) if n not in taken)


def run_tests(repo: Repo, command: list, cancelled=lambda: False, timeout: int = TEST_TIMEOUT) -> tuple:
    """(passed, the end of the output). Keys in the environment are not passed on."""
    env = {k: v for k, v in os.environ.items() if not _PRIVATE_ENV.search(k)}
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.Popen(command, cwd=repo.root, stdout=output, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, env=env, start_new_session=os.name != "nt",
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as error:
            return False, f"The tests could not be started: {error}"
        started = time.monotonic()
        why = ""
        while process.poll() is None:
            if cancelled() or time.monotonic() - started > timeout:
                why = "Stopped by you." if cancelled() else f"Stopped after {timeout} seconds."
                _stop_tree(process)
                break
            time.sleep(0.2)
        process.wait()
        size = output.seek(0, os.SEEK_END)
        output.seek(max(0, size - 8000))
        text = output.read().decode("utf-8", errors="replace")
    return (process.returncode == 0 and not why), "\n".join(filter(None, (text.strip(), why)))


def _stop_tree(process) -> None:
    """Stop the tests and whatever they started, and nothing else."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=30)
        else:
            import signal
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        process.kill()


def review(diff: str, task: str = "", cancelled=lambda: False) -> str:
    """The automatic checks, then what the model thinks of the diff."""
    lines = changes.concerns(diff)
    try:
        answer = llm_task.ask(
            f"{untrusted.wrap(diff[:CONTEXT_CHARS], 'a diff')}\n\nReview this change"
            + (f" made for the task: {task}" if task else "")
            + ". Name real bugs, security problems and missing tests, briefly. Say so if it looks right.",
            cancelled=cancelled)
        lines.append(f"Review by {answer.by}: {answer.text}")
    except ProviderError as error:
        lines.append(f"The AI review did not run: {error}")
    return "\n".join(lines)


def run(job, repo: Repo, task: str) -> str:
    """One task from start to report."""
    job.progress("Inspecting the project")
    names = inspect(repo, task, job.cancelled)
    job.progress("Planning the change: reading " + (", ".join(names[:6]) or "nothing yet"))
    proposal, plan, explanation, by = _ask_for_change(repo, task, names, "", job.cancelled)
    _approve_and_write(job, proposal, f"Code change: {task[:60]}", repo)
    _applied[str(repo.root)] = proposal
    written = list(proposal.paths)
    job.progress("Wrote " + ", ".join(written))

    command = repo.test_command()
    tested, output = "not run: no test setup was found", ""
    if command:
        job.progress("Waiting for you to allow running the tests")
        job.waiting(True)
        allowed = approvals.ask_and_wait("Run the tests", f"In {repo.root}:\n{' '.join(command)}\n\n"
                                         "This runs the project's code on your PC.", cancelled=job.cancelled)
        job.waiting(False)
        job.check()
        if not allowed:
            tested = "not run: you did not allow it"
        else:
            for round_number in range(FIX_ROUNDS + 1):
                job.progress("Running the tests")
                passed, output = run_tests(repo, command, job.cancelled)
                job.check()
                tested = "passed" if passed else "FAILED"
                if passed or round_number == FIX_ROUNDS:
                    break
                job.progress("The tests failed; working out a fix")
                touched = written + [f for f, _, _ in repo.around_errors(output)]
                try:
                    fix, _, _, _ = _ask_for_change(
                        repo, task, list(dict.fromkeys(touched)),
                        untrusted.wrap(output[-4000:], "the failing tests") +
                        "\nThe change is written but the tests fail. Fix the cause; do not weaken or remove tests.",
                        job.cancelled)
                    _approve_and_write(job, fix, "Fix for the failing tests", repo)
                except JobError as error:
                    job.progress(f"No fix was applied: {error}")
                    break
                _applied[str(repo.root)] = proposal = _merged(proposal, fix)
                written = list(proposal.paths)

    job.progress("Reviewing the change")
    findings = review(proposal.diff, task, job.cancelled)
    report = [f"# Code task: {task}", f"Folder: {repo.root}", f"Planned by {by}.", "## Plan",
              "\n".join(f"{i}. {step}" for i, step in enumerate(plan, 1)) or "No plan was given.",
              "## Changed", "\n".join(f"- {p}" for p in written), explanation, "## Tests",
              f"{' '.join(command[-3:]) if command else 'No command'}: {tested}"]
    if output:
        report.append("```\n" + output[-2500:].replace("```", "'''") + "\n```")
    report += ["## Review", findings, "Nothing was committed or pushed. “Undo the code change” puts the files back."]
    job.data.update(report="\n\n".join(r for r in report if r), files=written, tests=tested, diff=proposal.diff)
    return f"Changed {', '.join(written)}. Tests: {tested}. Nothing was committed."


def _merged(first, second):
    """Two proposals in a row as one, so that undo and review see the whole change."""
    held = {c.path: c for c in first.changes}
    for change in second.changes:
        if change.path in held:
            held[change.path] = changes.Change(change.path, held[change.path].before, change.after, change.crlf)
        else:
            held[change.path] = change
    return changes.Proposal(first.repo, list(held.values()))


def pull_request_text(repo: Repo, cancelled=lambda: False) -> str:
    """A title and description for the current branch, and where to open the pull request."""
    base, current = git.default_branch(repo.root), git.branch(repo.root)
    if not current or current == base:
        raise CodeError(f"You are on {base}. A pull request needs the work on a branch of its own.")
    against = f"origin/{base}" if git.git(repo.root, "rev-parse", "-q", "--verify", f"origin/{base}",
                                          check=False).strip() else base
    commits = git.git(repo.root, "log", "--format=- %s", f"{against}..HEAD", "--", check=False).strip()
    if not commits:
        raise CodeError(f"{current} has no commits beyond {base}.")
    stat = git.git(repo.root, "diff", "--stat", "--no-ext-diff", "--no-textconv", f"{against}...HEAD").strip()
    patch = git.git(repo.root, "diff", "--no-ext-diff", "--no-textconv", f"{against}...HEAD")[:30_000]
    material = untrusted.wrap(f"Commits:\n{commits}\n\n{stat}\n\n{patch}", "the branch")
    answer = llm_task.ask(f"{material}\n\nWrite a pull request title on the first line and then a short "
                          "description: what changes, why, and how to check it. Claim nothing the diff does not show; "
                          "do not say tests passed.", cancelled=cancelled)
    web = git.remote_web(repo.root)
    where = ""
    if web:
        compare = f"{web}/compare/{base}...{current}?expand=1" if "github.com" in web else \
            f"{web}/-/merge_requests/new?merge_request[source_branch]={current}"
        where = f"\n\nAfter pushing, open it here: {compare}"
    return f"{answer.text}{where}"
