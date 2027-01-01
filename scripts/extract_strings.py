"""Every sentence the interface can show, read from the source. `tests/test_translation_coverage.py`
holds `localization/` to this list.

A string counts when it is passed to something that puts it on screen. f-strings become templates,
`f"Saved: {path}"` -> "Saved: {path}", which the translation layer matches against composed text.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Every argument of these is shown.
SHOWN = {"QLabel", "QPushButton", "QCheckBox", "QGroupBox", "label", "push", "card", "Switch", "PillButton", "setText",
         "setTitle", "setWindowTitle", "setToolTip", "setPlaceholderText", "setAccessibleName", "setPlainText",
         "setAccessibleDescription", "addAction", "addItem", "addItems", "addTab", "say", "entry", "reader", "listing",
         "tr", "ntr", "notify", "_items", "field", "show_as", "_fl", "showMessage", "setPrefix", "setSuffix",
         "getOpenFileName", "getSaveFileName", "getExistingDirectory", "background", "_note_here", "show_status",
         "titled", "actions", "show_parts", "do"}
SHOWN.discard("do")
# Only these positions are shown.
SOME = {"IconButton": (1,), "request": (1, 2), "add": (1,), "append_log": (0,), "card_row": (0, 1), "lines": (2,),
        "language_picker": (1,), "_agent": (1,)}
# Module constants whose strings are shown.
TABLES = {"CHOICES", "KINDS", "_KEYS", "STEPS", "IDEAS", "NAV", "GROUPS", "TITLES", "HELP", "STATES", "_WORDS",
          "SECTIONS", "SCOPES", "ACTIONS", "TEXTS", "_TITLES", "LEVELS", "CATEGORIES", "_NAMES", "COMMANDS", "CARDS", "QUICK", "NOTES", "TAGLINE"}
FILES = ["ui.py", "widgets", "core/privacy_report.py", "core/health.py", "core/notifications.py",
         "core/update.py", "core/backups.py",
         "core/agents/registry.py", "core/workflows/templates.py", "core/integrations/services", "core/version.py", "core/data_control.py", "core/jobs.py", "core/confirm.py",
         "core/workflows/scheduler.py", "core/workflows/run.py", "core/workflows/store.py", "main.py",
         "memory/config_manager.py", "core/offline_fallback.py", "core/providers/usage.py"]
_LETTERS = re.compile(r"[A-Za-z]{2}")
_NOT_TEXT = re.compile(r"[{};]\s*\n|^\s*Q\w+\s*[#:\[{]|^(https?:|SYS:|\[)|^[\w.-]+\.(json|png|ico|ttf|py|txt|log|md)$"
                       r"|^[a-z0-9_.:/\\-]+$|^#[0-9a-fA-F]{3,8}$|color\s*:|background\s*:|font\s*:|border\s*:")


def _text(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out, used = "", set()
        for part in node.values:
            if isinstance(part, ast.Constant):
                out += str(part.value).replace("{", "{{").replace("}", "}}")
                continue
            name = re.sub(r"\W+", "_", ast.unparse(part.value)).strip("_").split("_")[-1] or "x"
            while name in used or not name.isidentifier():
                name = f"v{len(used)}" if not name.isidentifier() else name + "2"
            used.add(name)
            out += "{" + name + "}"
        return out
    return None


def _strings(node):
    """The strings inside an argument: a literal, an f-string, a list, a choice or a sum of them."""
    if (found := _text(node)) is not None:
        yield found
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for item in node.elts:
            yield from _strings(item)
    elif isinstance(node, ast.Dict):
        for item in node.values:
            yield from _strings(item)
    elif isinstance(node, ast.IfExp):
        yield from _strings(node.body)
        yield from _strings(node.orelse)
    elif isinstance(node, ast.BoolOp):
        for item in node.values:
            yield from _strings(item)


def wanted(text: str) -> bool:
    bare = re.sub(r"\{\w+\}", "", text)
    return bool(_LETTERS.search(bare)) and not _NOT_TEXT.search(text)


DESCRIBED = {"templates.py", "offline_fallback.py"}


def sentences(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            args = node.args if name in SHOWN else [a for i, a in enumerate(node.args) if i in SOME.get(name, ())]
            for arg in args:
                out.update(_strings(arg))
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") in TABLES for t in node.targets):
            for inner in ast.walk(node.value):
                if (found := _text(inner)) is not None:
                    out.add(found)
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            if getattr(node.exc.func, "id", "").endswith("Error") and node.exc.args:
                out.update(_strings(node.exc.args[0]))
        elif isinstance(node, ast.Dict) and path.name in DESCRIBED:  # elsewhere "description" is for the model
            for key, value in zip(node.keys, node.values):
                if getattr(key, "value", None) == "description" and (found := _text(value)) is not None:
                    out.add(found)
        elif isinstance(node, ast.keyword) and node.arg == "setup" and (found := _text(node.value)) is not None:
            out.add(found)
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:  # a workspace page's own name is its tab
                if isinstance(inner, ast.Assign) and getattr(inner.targets[0], "id", "") == "name":
                    out.update(_strings(inner.value))
    return {s.strip() for s in out if wanted(s)}


def every() -> dict:
    """sentence -> first file it was found in."""
    found: dict = {}
    for entry in FILES:
        target = ROOT / entry
        for path in sorted(target.rglob("*.py")) if target.is_dir() else [target]:
            for sentence in sentences(path):
                found.setdefault(sentence, path.relative_to(ROOT).as_posix())
    for sentence in EXTRA:
        found.setdefault(sentence, "scripts/extract_strings.py")
    return {sentence: path for sentence, path in found.items() if sentence not in NOT_WORDS}


# Key names, colour constants and the product's name are the same in every language.
NOT_WORDS = {"AW", "JARVIS 2.0", "PRI", "RED", "TEXT", "TEXT_DIM", "TEXT_MED", "Ctrl+M", "Ctrl+Space", "Esc"}

# Put together in code, where the reader of the source cannot see them.
EXTRA = (
    "Good morning.", "Good afternoon.", "Good evening.", "Good morning, {name}.", "Good afternoon, {name}.",
    "Good evening, {name}.", "Next: {message}, {when}.", "Next: {message}, {when}. You have {count}.",
    "You have {count}.", "What should we do first?", "{count} open task", "{count} open tasks",
    "Step {step} of {total}: {words}", "Paused. {words}", "What's my day?", "Remind me to…", "Open an app…",
    "Remind me to ", "Open ", "Run routine {name}", "Run {name}", "Dark", "Light", "System", "Running",
    "Waiting", "Paused", "Done", "Failed", "Cancelled", "Hold {chord} to talk", "Say “{phrase}”",
    "Connecting to Gemini", "Reconnecting to Gemini", "Connecting", "Reconnecting", "Start with Windows",
    "Start with the computer", "Open", "Quit", "Assistant", "You", "off", "day", "week", "when asked", "every day",
    "every weekday", "not connected", "connected", "expired", "waiting for you", "in use", "rejected",
    " (working now)", "{done} done, {failed} failed", "running", "waiting", "paused", "done", "failed",
    "cancelled", "a change is proposed", "an earlier version is kept",
    "(working now)", ", asked {times} times", "listening for the wake word", "wake word off", "push to talk",
    "open microphone while a voice session is on", "on", "off", "none", "day", "week", "as {who}", "Screen off", "Sees the whole desktop", "Sees {app}", "Sees the window you use",
    "Briefing", "Priorities", "Advice", "Deadlines", "Meetings", "Unanswered", "Project",
    "Who speaks, how fast, and which microphone is used.", "This PC", "Local server", "Own server",
    "Offline voice: simple commands run on this PC and nothing is sent. Click to change.",
    "Gemini Live answers, with the model {model}. Click to change.",
    "{model} answers, through api.anthropic.com. Click to change.",
    "{model} answers, on this PC. Click to change.", "{model} answers, at {host}. Click to change.",
)

# Permission questions and the names of the actions they ask about
EXTRA += ("Run this step again?",
    "{label}\nIt may already have happened. Look at the screen first.",
    "Add the meeting's action items to your tasks",
    "Run the project's tests twice",
    "Run the project's tests",
    "{root}\n\n{command}\n\nThis runs the project's own code.",
    "git: commit",
    "git: push",
    "git: new branch",
    "Undo the code change",
    "Replace your data with a backup",
    "Replaces what is kept now ({what}) with what is in {path}.",
    "Delete everything about you",
    "Removes everything the assistant keeps about you: memory, tasks, notes, reminders, calendar, goals, project list, document list, research, workflows, history and records. Your own files, settings, API keys and sign-ins stay. This cannot be undone. Export first if you want a copy.",
    "Keep this note about the app?",
    "Files",
    "Keyboard and mouse",
    "Browser",
    "Write and run code",
    "Send message",
    "Computer",
    "Games",
    "Browser click",
    "Browser download",
    "Browser navigate",
    "Browser type",
    "Click element",
    "Click point",
    "Close application",
    "Copy",
    "Copy file",
    "Create folder",
    "Delete file",
    "Double click element",
    "Drag drop",
    "Find element",
    "Focus window",
    "Hotkey",
    "Launch process",
    "Launch terminal",
    "Move file",
    "Open application",
    "Open URL",
    "Paste",
    "Press key",
    "Read screen",
    "Read window",
    "Rename file",
    "Right click element",
    "Run command",
    "Screenshot",
    "Scroll",
    "Select item",
    "Set value",
    "Toggle element",
    "Type text",
    "Wait for condition",)


if __name__ == "__main__":
    json.dump(every(), sys.stdout, ensure_ascii=False, indent=0)
