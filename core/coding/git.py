"""git, run so that looking at a repository cannot run the repository's own programs.

A repository's settings can name programs that git starts (filters, hooks, external diff
tools, a different ssh). Hooks and the monitor are switched off on every call, and when the
repository's own settings name any other program, no git command is run in it at all.
There is no force, reset, clean or rebase here.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

TIMEOUT = 60
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_RUNS_SOMETHING = re.compile(
    r"^(core\.(fsmonitor|hookspath|sshcommand|pager|editor|askpass|alternaterefscommand|gitproxy|worktree)"
    r"|filter\..+\.(clean|smudge|process)|diff\.external|diff\..+\.(textconv|command)|merge\..+\.driver"
    r"|alias\..+|credential(\..+)?\.helper|gpg(\..+)?\.program|include(if)?\..*|remote\..+\.(uploadpack|receivepack"
    r"|proxy|vcs)|url\..+\.(insteadof|pushinsteadof)|uploadpack\..+|sequence\.editor|interactive\.difffilter"
    r"|protocol\..+\.allow|http\..*sslverify)$", re.IGNORECASE)


class GitError(RuntimeError):
    """A sentence about why git did not do it."""


def available() -> bool:
    return shutil.which("git") is not None


def is_repository(folder: Path) -> bool:
    return (Path(folder) / ".git").exists()


def _run(folder: Path, arguments: list, timeout: int = TIMEOUT) -> subprocess.CompletedProcess:
    command = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false",
               "--no-pager", *arguments]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        return subprocess.run(command, cwd=folder, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env, creationflags=_NO_WINDOW)
    except FileNotFoundError:
        raise GitError("git is not installed on this PC.") from None
    except subprocess.TimeoutExpired:
        raise GitError("git took too long and was stopped.") from None


def risky_settings(folder: Path) -> list:
    """Names of the repository's own settings that would make git run or redirect something."""
    listed = _run(folder, ["config", "--local", "--no-includes", "--name-only", "--list"])
    if listed.returncode != 0:
        raise GitError("The repository's settings could not be read.")
    return sorted({name for name in listed.stdout.splitlines() if _RUNS_SOMETHING.match(name)
                   and name.lower() not in ("core.fsmonitor", "core.hookspath")})


def git(folder: Path, *arguments: str, check: bool = True, timeout: int = TIMEOUT) -> str:
    if not is_repository(folder):
        raise GitError("That folder is not a git repository.")
    risky = risky_settings(folder)
    if risky:
        raise GitError("This repository's own settings would make git run or redirect something "
                       f"({', '.join(risky[:5])}), so no git command was run in it.")
    done = _run(folder, list(arguments), timeout)
    if check and done.returncode != 0:
        raise GitError((done.stderr or done.stdout).strip()[:500] or "git failed.")
    return done.stdout


def branch(folder: Path) -> str:
    return git(folder, "branch", "--show-current").strip()


def status(folder: Path) -> str:
    return git(folder, "status", "--short", "--branch", "--ignore-submodules=all").strip()


def changed_files(folder: Path) -> list:
    """Files with work not yet committed, new ones included."""
    out = git(folder, "status", "--porcelain", "-z", "--untracked-files=all", "--ignore-submodules=all")
    entries, files, skip = out.split("\0"), [], False
    for entry in entries:
        if skip:  # the old name of a rename
            skip = False
            continue
        if len(entry) > 3:
            files.append(entry[3:])
            skip = entry[0] in "RC"
    return files


def diff(folder: Path, files: list | None = None) -> str:
    head = git(folder, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()
    base = ["HEAD"] if head else []
    return git(folder, "diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", *base, "--",
               *(files or []))


def log(folder: Path, count: int = 10) -> str:
    return git(folder, "log", f"-{count}", "--no-show-signature", "--format=%h %ad %an: %s", "--date=short",
               check=False).strip()


def default_branch(folder: Path) -> str:
    ref = git(folder, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False).strip()
    if ref:
        return ref.split("/", 1)[-1]
    names = git(folder, "branch", "--format=%(refname:short)", check=False).split()
    return next((n for n in ("main", "master") if n in names), "main")


def good_branch_name(folder: Path, name: str) -> str:
    name = str(name or "").strip()
    if not name or name.startswith("-") or _run(folder, ["check-ref-format", "--branch", name]).returncode != 0:
        raise GitError(f"“{name}” is not a usable branch name.")
    return name


def create_branch(folder: Path, name: str) -> str:
    """A new branch from where we are; uncommitted work comes along untouched."""
    name = good_branch_name(folder, name)
    git(folder, "switch", "-c", name)
    return f"Now on the new branch {name}."


def commit(folder: Path, files: list, message: str) -> str:
    """Commit these files only; anything else staged or changed stays as it is."""
    if not files:
        raise GitError("There is nothing to commit.")
    if not message.strip():
        raise GitError("A commit needs a message.")
    git(folder, "add", "--", *files)
    git(folder, "commit", "--no-verify", "--no-gpg-sign", "-m", message.strip(), "--only", "--", *files)
    return f"Committed {len(files)} file{'s' * (len(files) != 1)}: {log(folder, 1)}"


def push(folder: Path) -> str:
    """Send the current branch, never by force and never straight to the main branch."""
    current = branch(folder)
    if not current:
        raise GitError("No branch is checked out.")
    if current in (default_branch(folder), "main", "master"):
        raise GitError(f"{current} is the main branch. Put the work on a branch of its own first.")
    git(folder, "push", "--no-verify", "-u", "origin", f"refs/heads/{current}:refs/heads/{current}", timeout=180)
    return f"Pushed {current}."


def remote_web(folder: Path) -> str:
    """The repository's web page, for a GitHub or GitLab remote; "" otherwise."""
    url = git(folder, "config", "--get", "remote.origin.url", check=False).strip()
    found = re.match(r"^(?:https://(?:[^@/]+@)?|git@|ssh://git@)(github\.com|gitlab\.com)[:/](.+?)(?:\.git)?/?$", url)
    return f"https://{found[1]}/{found[2]}" if found else ""
