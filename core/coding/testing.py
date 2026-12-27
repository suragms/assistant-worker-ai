"""What a test run showed. Numbers are only ever read from the run or from a report on disk."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from core.coding.repo import CodeError, Repo

_KINDS = (("missing dependency", r"ModuleNotFoundError|ImportError|Cannot find module"),
          ("timeout", r"Timeout|timed out"),
          ("assertion", r"\bassert|AssertionError|Expected"),
          ("network", r"ConnectionError|ECONNREFUSED|getaddrinfo"),
          ("permission", r"PermissionError|EACCES"))


def summarise(output: str) -> dict:
    """{"counts": {"passed": n, ...}, "failures": [{"test", "kind", "why"}]} from pytest's short summary."""
    counts: dict = {}
    for line in reversed(str(output).splitlines()):
        if re.search(r"\bin [\d.]+s\b", line):
            counts = {word.rstrip("s") if word == "errors" else word: int(n)
                      for n, word in re.findall(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed)", line)}
            break
    failures = []
    for test, why in re.findall(r"^(?:FAILED|ERROR) (\S+)(?: - (.*))?$", str(output), re.M):
        kind = next((k for k, pattern in _KINDS if re.search(pattern, why)), "error")
        failures.append({"test": test, "kind": kind, "why": why[:200]})
    return {"counts": counts, "failures": failures}


def compare(first: str, second: str) -> list:
    """Tests that failed in one run and not in the other, with nothing changed between."""
    a, b = ({f["test"] for f in summarise(o)["failures"]} for o in (first, second))
    return sorted(a ^ b)


def untested(repo: Repo, limit: int = 40) -> list:
    """Python files that no test file names. A name is not coverage: this only says where to look."""
    tests, others = [], []
    for name in repo.files():
        if not name.endswith(".py"):
            continue
        stem = Path(name).stem
        if stem.startswith("test_") or name.startswith("tests/") or "/tests/" in name:
            tests.append(name)
        elif stem not in ("__init__", "conftest", "setup"):
            others.append(name)
    text = ""
    for name in tests:
        try:
            text += repo.read(name) + "\n"
        except (CodeError, OSError):
            continue
    return [n for n in others if not re.search(rf"\b{re.escape(Path(n).stem)}\b", text)][:limit]


def coverage(repo: Repo) -> str:
    """The figure in an existing coverage report, with its date; never an estimate."""
    report = repo.root / "coverage.xml"
    try:
        head = report.read_text(encoding="utf-8", errors="replace")[:2000]
        written = re.search(r'<coverage[^>]*\bline-rate="([\d.]+)"', head)
        if written is None:
            raise ValueError("no line rate")
        rate = float(written[1])
    except (OSError, ValueError):
        return "No coverage report (coverage.xml) is in the project, so no coverage figure is given."
    when = datetime.fromtimestamp(report.stat().st_mtime).strftime("%d %B %Y")
    return f"coverage.xml from {when} reports {rate:.0%} of lines run. It may be older than the code."
