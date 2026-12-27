"""Work in an existing code project: look, search, change with tests, review, and git with a yes."""
from __future__ import annotations

from core import confirm, jobs
from core.coding import changes, engine, git, scan, testing
from core.coding.repo import CodeError, Repo
from core.knowledge import projects
from core.providers.base import ProviderError
from core.untrusted import Failed


def _repo(parameters: dict) -> Repo:
    folder = str(parameters.get("folder") or "").strip()
    if not folder:
        named = projects.find(str(parameters.get("project") or "")) or projects.current()
        folder = named["folder"] if named else ""
    elif not parameters.get("project"):
        known = projects.find(folder)  # "my shop app" rather than a path
        folder = known["folder"] if known and known["folder"] else folder
    return Repo(folder)


def handle(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "inspect")
    text = str(parameters.get("text") or "").strip()
    try:
        repo = _repo(parameters)
        if action == "inspect":
            return repo.overview()
        if action == "search":
            found = repo.search(text)
            return "\n".join(f"{f}:{n}: {line}" for f, n, line in found) or f"“{text}” was not found."
        if action == "errors":
            found = repo.around_errors(text)
            return "\n\n".join(f"{f}, line {n}:\n{snippet}" for f, n, snippet in found) \
                or "The message does not point at a file in this project."
        if action == "test":
            command = repo.test_command()
            if not command:
                return Failed("No usual way of running this project's tests was found.")

            def run():
                passed, output = engine.run_tests(repo, command)
                places = "\n\n".join(f"{f}, line {n}:\n{s}" for f, n, s in repo.around_errors(output)[:4])
                report = f"Tests {'passed' if passed else 'FAILED'}.\n{output[-4000:]}"
                return report + (f"\n\nWhere the errors point:\n{places}" if places else "")

            return confirm.request("coding_test", "Run the project's tests",
                                   f"{repo.root}\n\n{' '.join(command)}\n\nThis runs the project's own code.", run)
        if action == "scan":
            return scan.report(scan.scan(repo))
        if action == "test_gaps":
            missing = testing.untested(repo)
            listed = "Python files no test names:\n" + "\n".join(missing) if missing else "Every Python file is named by a test."
            return f"{listed}\n\n{testing.coverage(repo)}"
        if action == "test_check":
            return _test_check(repo)
        if action == "dependencies":
            return repo.dependencies()
        if action == "task":
            if not text:
                return "Say what should be changed."
            job = jobs.start("coding", f"Code: {text}", lambda job: engine.run(job, repo, text))
            return jobs.started_note(job) + " It will ask on screen before writing or running anything."
        if action == "git_status":
            return git.status(repo.root) + "\n\nRecent commits:\n" + git.log(repo.root, 5)
        if action == "git_diff":
            return git.diff(repo.root)[:8000] or "No uncommitted changes to tracked files."
        if action == "review":
            diff = git.diff(repo.root)
            return engine.review(diff, text) if diff else "No uncommitted changes to review."
        if action == "pull_request":
            return engine.pull_request_text(repo)
        if action == "undo_change":
            proposal = engine.last_change(repo)
            if proposal is None:
                return "No code change of this session can be undone here."
            return confirm.request("coding_undo", "Undo the code change",
                                   f"{repo.root}\n\n" + "\n".join(proposal.paths), lambda: changes.revert(proposal))
        if action == "branch":
            name = git.good_branch_name(repo.root, parameters.get("branch", ""))
            return confirm.request("coding_branch", "git: new branch", f"{repo.root}\n\n{name}",
                                   lambda: _quietly(git.create_branch, repo.root, name))
        if action == "commit":
            return _commit(repo, parameters)
        if action == "push":
            current = git.branch(repo.root)
            detail = (f"{repo.root}\n\nBranch {current} to {git.remote_web(repo.root) or 'origin'}\n\n"
                      f"{git.log(repo.root, 5)}")
            return confirm.request("coding_push", "git: push", detail, lambda: _quietly(git.push, repo.root))
        return f"Unknown action: {action}"
    except (CodeError, git.GitError, ProviderError, jobs.JobError) as error:
        return Failed(error)
    except OSError as error:
        return Failed(f"That did not work: {error}")


def _test_check(repo: Repo) -> str:
    command = repo.test_command()
    if not command:
        return Failed("No usual way of running this project's tests was found.")

    def run():
        first, one = engine.run_tests(repo, command)
        second, two = engine.run_tests(repo, command)
        found = testing.summarise(one)
        lines = [f"First run {'passed' if first else 'FAILED'}, second {'passed' if second else 'FAILED'}."]
        if found["counts"]:
            lines.append(", ".join(f"{n} {word}" for word, n in found["counts"].items()) + " (first run)")
        lines += [f"- {f['test']}: {f['kind']} — {f['why']}" for f in found["failures"][:20]]
        changed = testing.compare(one, two)
        lines.append("Gave a different answer the second time, so unreliable: " + ", ".join(changed) if changed
                     else "No test changed its answer between the two runs.")
        return "\n".join(lines) if found["counts"] else "\n".join(lines) + "\n" + one[-2000:]

    return confirm.request("coding_test", "Run the project's tests twice",
                           f"{repo.root}\n\n{' '.join(command)}\n\nThis runs the project's own code.", run)


def _commit(repo: Repo, parameters: dict) -> str:
    message = str(parameters.get("message") or "").strip()
    if not message:
        return "A commit needs a message."
    changed = git.changed_files(repo.root)
    wanted = [str(f).replace("\\", "/") for f in parameters.get("files") or []]
    if not wanted:
        last = engine.last_change(repo)
        wanted = last.paths if last else []
    files = [f for f in changed if f in wanted] if wanted else []
    if not files:
        listing = "\n".join(changed[:40]) or "none"
        return f"Say which files to commit. Files with changes:\n{listing}"
    for name in files:
        repo.path(name)  # keys are not committed
    concerns = changes.concerns(git.diff(repo.root, files))
    detail = f"{repo.root} on {git.branch(repo.root)}\n\n{message}\n\n" + "\n".join(files)
    if concerns:
        detail += "\n\nLook first:\n" + "\n".join(concerns)
    return confirm.request("coding_commit", "git: commit", detail,
                           lambda: _quietly(git.commit, repo.root, files, message))


def _quietly(operation, *arguments) -> str:
    try:
        return operation(*arguments)
    except git.GitError as error:
        return f"Not done: {error}"


TOOL = {
    "name": "coding",
    "description": ("Work in an existing code project on this PC: overview, search, find where an error comes from, "
                    "scan for likely bugs, find untested files, run tests twice to find unreliable ones, "
                    "check dependencies, carry out a change (plan, diff to approve, tests, review, report), review "
                    "uncommitted work, git status/diff/branch/commit/push, pull request text, and undo the last "
                    "change. To create a brand new project use dev_agent instead."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["inspect", "search", "errors", "test", "test_check", "test_gaps", "scan", "dependencies", "task", "git_status",
                                                  "git_diff", "review", "branch", "commit", "push", "pull_request",
                                                  "undo_change"]},
            "folder": {"type": "STRING", "description": "The project's folder, or its saved name; empty for the current project"},
            "text": {"type": "STRING", "description": "For task: what to change, in full. For search: the text. For errors: the error message"},
            "branch": {"type": "STRING", "description": "For branch: the new branch's name"},
            "message": {"type": "STRING", "description": "For commit: the message"},
            "files": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "For commit: the files; empty for the last change's files"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
