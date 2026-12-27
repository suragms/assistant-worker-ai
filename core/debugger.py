"""What an error message, stack trace or log shows, and what it only suggests.

"Confirmed" holds what the text itself states or what was checked in the project. Everything else
is "possible". Nothing is changed here and nothing is sent anywhere.
"""
from __future__ import annotations

import re

from core.app_logging import redact

_LAST = re.compile(r"^\s*(?:[\w.]+(?:Error|Exception|Warning|Exit|Interrupt)|Error)\b.*$", re.M)

# (kind, pattern, what the message states, what might be behind it, what to check)
_KINDS = [
    ("missing module", r"No module named '([\w.]+)'|Cannot find module '([^']+)'",
     "The program could not import {0}.",
     ["The package is not installed in the environment that ran it.", "A different Python or Node ran it than you expect.",
      "A file in the project has the same name and hides the package."],
     ["Check which interpreter ran it, then whether {0} is installed there."]),
    ("missing key", r"KeyError: (.+)", "A lookup used the key {0}, which was not there.",
     ["The data has another shape than the code expects.", "The key is spelled differently."],
     ["Print the keys that are there at that line."]),
    ("empty value", r"'NoneType' object|Cannot read propert(?:y|ies).*(?:undefined|null)",
     "A value was empty where the code expected an object.",
     ["Something earlier returned nothing, often a lookup or a failed call."],
     ["Follow the value back from that line to where it was set."]),
    ("database", r"database is locked|no such table|no such column|disk image is malformed|OperationalError|"
                 r"IntegrityError|UniqueViolation|violates .{0,20}constraint|psycopg2|SQLSTATE", "The database refused the operation.",
     ["Another process holds it.", "A migration has not run.", "The file is damaged."],
     ["Back the database up before changing anything, then check migrations and other running copies."]),
    ("api limit", r"\b429\b|rate.?limit|quota", "The service refused because of a limit.",
     ["Too many requests in a short time.", "The account's quota is used up."], ["Wait, then check the account's usage page."]),
    ("sign-in", r"\b40[13]\b|Unauthorized|Forbidden|invalid.{0,10}api.?key", "The service refused the credentials.",
     ["The key is wrong, expired or lacks a permission."], ["Check the key in Settings. Do not paste it into a chat."]),
    ("network", r"ConnectionError|ConnectionRefused|ECONNREFUSED|timed? ?out|Max retries|getaddrinfo|SSL",
     "A network call did not get through.",
     ["The other side is down or the address is wrong.", "A firewall, proxy or certificate is in the way."],
     ["Open the address another way, and check the host and port in the configuration."]),
    ("bad data", r"JSONDecodeError|Unexpected token|UnicodeDecodeError", "Text could not be read as the expected format.",
     ["An error page or empty answer came back instead of data.", "The file is damaged or in another encoding."],
     ["Look at the first lines of what was actually received."]),
    ("permission", r"PermissionError|EACCES|Access is denied", "The system refused access.",
     ["Another program has the file open.", "The account lacks rights to that folder."],
     ["Close other programs using it; do not run everything as administrator to get past it."]),
    ("missing file", r"FileNotFoundError|ENOENT|No such file", "A file or folder was not there.",
     ["The program was started from another folder.", "The file was moved or never created."],
     ["Check the full path in the message."]),
    ("recursion", r"RecursionError|maximum call stack|StackOverflow", "Calls went deeper than the limit.",
     ["A function calls itself with no case that stops it.", "Two functions or properties call each other."],
     ["Find the repeating lines in the stack trace."]),
    ("memory", r"MemoryError|out of memory|heap limit|OutOfMemory", "The program ran out of memory.",
     ["Something is loaded whole that could be read in parts.", "A list or cache only ever grows."],
     ["Watch memory use while repeating the action."]),
    ("port in use", r"Address already in use|EADDRINUSE", "The network port was taken already.",
     ["An earlier copy of the program is still running.", "Another program uses the same port."],
     ["See what holds the port before stopping anything."]),
    ("arithmetic", r"ZeroDivisionError|OverflowError|FloatingPointError", "A calculation could not be done.",
     ["An empty list or a zero count reached a division."], ["Print the values just before that line."]),
    ("syntax", r"SyntaxError|IndentationError", "The code could not be parsed.",
     ["A recent edit left a bracket, quote or indent wrong."], ["Look at that line and the one above it."]),
]


def analyse(text: str, repo=None) -> dict:
    text = redact(str(text or ""))[-20_000:]
    lines = _LAST.findall(text)
    error = (lines[-1] if lines else (text.strip().splitlines() or [""])[-1]).strip()[:300]
    found: dict = {"kind": "unknown", "error": error, "confirmed": [], "possible": [], "next": [], "where": []}
    if error:
        found["confirmed"].append(f"The program reported: {error}")
    for kind, pattern, states, possible, check in _KINDS:
        match = re.search(pattern, error, re.I) or re.search(pattern, text, re.I)
        if not match:
            continue
        name = next((g for g in match.groups() if g), "").strip()
        found.update(kind=kind, possible=list(possible), next=[c.format(name) for c in check])
        found["confirmed"].append(states.format(name))
        if kind == "missing module" and repo is not None:
            _declared(found, repo, name.split(".")[0])
        break
    else:
        found["next"] = ["Reproduce it and keep the full message and stack trace."]
    if repo is not None:
        found["where"] = [(f, line) for f, line, _ in repo.around_errors(text)]
    return found


def _declared(found: dict, repo, module: str) -> None:
    files = [n for n in repo.files() if re.search(r"(^|/)(requirements[\w\-]*\.txt|pyproject\.toml|package\.json)$", n)]
    if not files:
        return
    text = " ".join(repo.read(n) for n in files).lower()
    if module.lower() not in text and module.lower().replace("_", "-") not in text:
        found["confirmed"].append(f"{module} is not declared in {', '.join(files[:3])} under that name.")
    else:
        found["confirmed"].append(f"The project's dependency files mention {module}.")


def repeated(log: str, limit: int = 10) -> list:
    """Error lines that keep coming back, numbers aside: {"message", "count", "first", "last"}."""
    groups: dict = {}
    for line in redact(str(log or "")).splitlines():
        if not re.search(r"\b(ERROR|CRITICAL|Exception|Traceback)\b|\w+Error:", line):
            continue
        stamp = re.match(r"^\s*(\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d)", line)
        message = line[stamp.end():] if stamp else line
        key = re.sub(r"\d+", "N", " ".join(message.split()))[:200]
        group = groups.setdefault(key, {"message": " ".join(message.split())[:200], "count": 0,
                                        "first": stamp[1] if stamp else "", "last": ""})
        group["count"] += 1
        group["last"] = stamp[1] if stamp else ""
    return sorted(groups.values(), key=lambda g: g["count"], reverse=True)[:limit]


def report(found: dict) -> str:
    out = [f"# Error analysis: {found['kind']}", found["error"]]
    if found["where"]:
        out.append("In your files: " + ", ".join(f"{f} line {n}" for f, n in found["where"][:6]))
    out.append("## Confirmed")
    out += [f"- {line}" for line in found["confirmed"]] or ["- Nothing."]
    if found["possible"]:
        out += ["## Possible causes, not checked", *[f"- {line}" for line in found["possible"]]]
    out += ["## Check next", *[f"- {line}" for line in found["next"]], "", "Nothing was changed."]
    return "\n".join(out)
