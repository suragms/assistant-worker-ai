"""A look through a whole project for mistakes that can be seen without running it.

It finds patterns, so most are "worth checking". Only a file that does not parse is a certain fault.
No value that looks like a key is ever repeated.
"""
from __future__ import annotations

import ast
import re

from core.coding.changes import _RISKS, _SECRETS
from core.coding.repo import CodeError, Repo

_ORDER = {"high": 0, "medium": 1, "low": 2}
_CODE = (".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs", ".cs", ".php", ".rb")
_SERIOUS = ("certificate", "shell", "code", "query")


def _finding(severity, file, line, what, certain=False) -> dict:
    return {"severity": severity, "file": file, "line": line, "what": what, "certain": certain}


def _python(name: str, text: str) -> list:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError) as error:
        return [_finding("high", name, getattr(error, "lineno", 1) or 1, "does not parse, so it cannot run", True)]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            found.append(_finding("medium", name, node.lineno, "a bare except also swallows stop requests and typos"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(isinstance(d, (ast.List, ast.Dict, ast.Set)) for d in [*node.args.defaults, *node.args.kw_defaults] if d):
                found.append(_finding("medium", name, node.lineno,
                                      f"{node.name} has a list or dict as a default, shared between calls"))
    return found


def scan(repo: Repo, limit: int = 40) -> list:
    found = []
    for name in repo.files():
        if not name.endswith(_CODE):
            continue
        try:
            text = repo.read(name)
        except (CodeError, OSError):
            continue
        if name.endswith(".py"):
            found += _python(name, text)
        in_tests = re.search(r"(^|/)tests?/|(^|/)test_|\.test\.", name)
        for number, line in enumerate(text.splitlines(), 1):
            if in_tests:
                break  # tests use made-up keys and odd calls on purpose
            if any(re.search(p, line) for p in _SECRETS):
                found.append(_finding("high", name, number, "looks like a password or key written into the code"))
            found += [_finding("high" if any(w in why for w in _SERIOUS) else "medium", name, number, why)
                      for pattern, why in _RISKS if re.search(pattern, line)]
    return sorted(found, key=lambda f: (_ORDER[f["severity"]], not f["certain"], f["file"], f["line"]))[:limit]


def report(found: list) -> str:
    if not found:
        return ("The scan found nothing of the kinds it looks for (syntax, risky calls, keys in code, bare except, "
                "shared defaults). That does not show the project has no bugs.")
    lines = [f"# Scan: {len(found)} places to look at", "## Found"]
    lines += [f"- {f['severity']} · {f['file']}:{f['line']}: {f['what']}" + ("" if f["certain"] else " (check it)")
              for f in found]
    lines += ["## Plan", "1. Start at the top: the list is in order of seriousness.",
              "2. For each, first write a test that shows the fault; if none can, it may not be one.",
              "3. Change one thing at a time, on a branch of its own, and run all the tests after each.",
              "4. A key found in code must also be replaced at the service: removing the line leaves it in history.",
              "", "Nothing was changed."]
    return "\n".join(lines)
