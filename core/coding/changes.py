"""Proposed edits: worked out in memory, shown as a diff, written only if nothing moved meanwhile.

An edit replaces one exact stretch of a file, so everything else in the file, the user's
uncommitted work included, stays as it is.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from core.coding.repo import CodeError, Repo

MAX_EDITS = 30
MAX_DIFF = 20_000  # what the question on screen can show in full


@dataclass
class Change:
    path: str
    before: str | None  # None: a new file
    after: str
    crlf: bool = False


@dataclass
class Proposal:
    repo: Repo
    changes: list = field(default_factory=list)

    @property
    def diff(self) -> str:
        out = []
        for change in self.changes:
            old = (change.before or "").splitlines()
            out += difflib.unified_diff(old, change.after.splitlines(),
                                        f"a/{change.path}" if change.before is not None else "/dev/null",
                                        f"b/{change.path}", lineterm="")
        return "\n".join(out)

    @property
    def paths(self) -> list:
        return [c.path for c in self.changes]


def propose(repo: Repo, edits: list) -> Proposal:
    """`edits`: {"file", "find", "replace"} to change a stretch, {"file", "content"} for a new file."""
    if not isinstance(edits, list) or not edits:
        raise CodeError("No change was proposed.")
    if len(edits) > MAX_EDITS:
        raise CodeError("That is too many edits for one change. Ask for it in smaller parts.")
    held: dict = {}
    for edit in edits:
        if not isinstance(edit, dict):
            raise CodeError("A proposed edit was not understood.")
        name = str(edit.get("file") or "").strip().replace("\\", "/").removeprefix("./")
        target = repo.path(name)
        change = held.get(name)
        if change is None:
            if target.exists():
                raw = repo.read(name)
                change = Change(name, raw.replace("\r\n", "\n"), raw.replace("\r\n", "\n"), "\r\n" in raw)
            else:
                change = Change(name, None, "")
            held[name] = change
        if "content" in edit:
            if change.before is not None:
                raise CodeError(f"{name} already exists; it is changed with find and replace, not overwritten.")
            change.after = str(edit["content"]).replace("\r\n", "\n")
            continue
        find = str(edit.get("find") or "").replace("\r\n", "\n")
        replace = str(edit.get("replace") or "").replace("\r\n", "\n")
        if change.before is None and not change.after:
            raise CodeError(f"There is no file {name} to change.")
        count = change.after.count(find) if find else 0
        if count != 1:
            raise CodeError(f"The text to replace in {name} was found {count} times; it has to be exactly once.")
        change.after = change.after.replace(find, replace)
    proposal = Proposal(repo, [c for c in held.values() if c.after != c.before and not (c.before is None and not c.after)])
    if not proposal.changes:
        raise CodeError("The proposed change changes nothing.")
    if len(proposal.diff) > MAX_DIFF:
        raise CodeError("The change is too large to review on screen. Ask for it in smaller parts.")
    return proposal


def _current(proposal: Proposal, change: Change) -> str | None:
    path = proposal.repo.path(change.path)
    if not path.exists():
        return None
    return proposal.repo.read(change.path).replace("\r\n", "\n")


def _write(proposal: Proposal, change: Change, text: str) -> None:
    path = proposal.repo.path(change.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", "\r\n" if change.crlf else "\n").encode("utf-8"))


def apply(proposal: Proposal) -> list:
    """Write every change, or none: a file that moved since the diff was made stops it all."""
    for change in proposal.changes:
        if _current(proposal, change) != change.before:
            raise CodeError(f"{change.path} changed after the diff was shown, so nothing was written.")
    done = []
    try:
        for change in proposal.changes:
            _write(proposal, change, change.after)
            done.append(change)
    except OSError as error:
        _restore(proposal, done)
        raise CodeError(f"A file could not be written, and the others were put back ({error}).") from None
    return proposal.paths


def _restore(proposal: Proposal, changes: list) -> list:
    kept = []
    for change in changes:
        if _current(proposal, change) != change.after:
            kept.append(change.path)  # edited since: left as the user has it
        elif change.before is None:
            proposal.repo.path(change.path).unlink()
        else:
            _write(proposal, change, change.before)
    return kept


def revert(proposal: Proposal) -> str:
    """Put the files back as they were before this change."""
    kept = _restore(proposal, proposal.changes)
    if kept:
        return f"Put back, except {', '.join(kept)}: edited since, so left alone."
    return f"Put back {len(proposal.changes)} file{'s' * (len(proposal.changes) != 1)}."


_SECRETS = (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bAKIA[0-9A-Z]{16}\b", r"\bgh[pousr]_[A-Za-z0-9]{30,}",
            r"\bsk-[A-Za-z0-9_\-]{20,}", r"\bAIza[0-9A-Za-z_\-]{30,}", r"\bxox[baprs]-[A-Za-z0-9\-]{10,}",
            r"(?i)\b(password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']")
_RISKS = ((r"\beval\s*\(|\bexec\s*\(", "runs text as code"),
          (r"""\.execute(?:many)?\s*\(\s*(?:f["']|["'][^"']*["']\s*(?:%|\+|\.format\())""", "builds a database query from text"), (r"shell\s*=\s*True", "runs a command through the shell"),
          (r"verify\s*=\s*False|rejectUnauthorized\s*:\s*false", "turns off certificate checking"),
          (r"\bos\.system\s*\(", "runs a shell command"), (r"rm\s+-rf|shutil\.rmtree|rmdir\s+/s", "deletes folders"),
          (r"\bpickle\.loads?\s*\(|yaml\.load\s*\((?!.*SafeLoader)", "loads data that can run code"))


def concerns(diff: str) -> list:
    """What in the added lines deserves a second look, found without the AI."""
    found, name = [], ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:].removeprefix("b/")
        elif line.startswith("+"):
            text = line[1:]
            if any(re.search(p, text) for p in _SECRETS):
                found.append(f"{name}: an added line looks like a password or key")
            found += [f"{name}: {why}: {text.strip()[:100]}" for pattern, why in _RISKS if re.search(pattern, text)]
    return list(dict.fromkeys(found))[:20]
