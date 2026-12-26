"""What a shared window shows, worked out from its controls: no picture and no AI needed.

The words come from other programs, so a caller that hands them to a model must send them as
outside data. Text being edited is not read as a message: source code is full of "error".
"""
from __future__ import annotations

import re

from core import untrusted
from core.screen_context import ScreenContext

_ERROR = re.compile(r"\b(error|failed|failure|cannot|can't|could not|couldn't|exception|not found|denied|"
                    r"crash(ed)?|invalid|unable to|stopped working|not responding)\b", re.I)
_WARNING = re.compile(r"\b(warning|are you sure|unsaved|not saved|will be (deleted|lost))\b", re.I)
_MESSAGE_ROLES = {"Text", "Window", "StatusBar", "ToolTip", "TitleBar", "Custom", "Pane", "Group"}
_APPS = {
    "web browser": "chrome msedge firefox brave opera vivaldi",
    "code editor": "code devenv pycharm64 idea64 rider64 webstorm64 sublime_text notepad++",
    "terminal": "windowsterminal cmd powershell pwsh",
    "office program": "winword excel powerpnt outlook olk onenote",
    "file manager": "explorer",
    "chat program": "slack teams ms-teams discord telegram whatsapp",
}
SHOWN = 8


def application(process: str) -> str:
    stem = str(process or "").lower().removesuffix(".exe")
    return next((kind for kind, names in _APPS.items() if stem in names.split()), "program")


def _named(context: ScreenContext, roles=None) -> list:
    """The names of what can be read, once each, in the order seen."""
    found = (" ".join(e.name.split())[:200] for e in context.visible_elements
             if e.name and not e.password and (roles is None or e.role in roles))
    return list(dict.fromkeys(name for name in found if name))


def errors(context: ScreenContext) -> list:
    return [n for n in _named(context, _MESSAGE_ROLES) if _ERROR.search(n)]


def warnings(context: ScreenContext) -> list:
    return [n for n in _named(context, _MESSAGE_ROLES) if _WARNING.search(n) and not _ERROR.search(n)]


def dialogs(context: ScreenContext) -> list:
    """Windows inside the shared window: message boxes and dialogs."""
    return list(dict.fromkeys(e.name or "(untitled)" for e in context.visible_elements
                              if e.role == "Window" and e.parent_id))


def new_errors(before: ScreenContext, after: ScreenContext) -> list:
    seen = set(errors(before))
    return [message for message in errors(after) if message not in seen]


def describe(context: ScreenContext) -> str:
    kind = application(context.active_process)
    lines = [f"Window: {context.active_window_title} ({context.active_process}, a {kind})"]
    for label, found in (("Error messages", errors(context)), ("Warnings", warnings(context)),
                         ("Open dialogs", dialogs(context))):
        if found:
            lines.append(f"{label}: " + " | ".join(found[:SHOWN]))
    if not errors(context):
        lines.append("No error message is visible among the controls. A picture may still show one.")
    buttons = [n for n in _named(context, {"Button"})][:SHOWN * 2]
    if buttons:
        lines.append("Buttons: " + ", ".join(buttons))
    if context.truncated:
        lines.append("The window has more controls than were read.")
    return "\n".join(lines)


def with_question(question: str, context: ScreenContext) -> str:
    """The question to send with a picture, together with what the window's controls say."""
    return f"{question}\n\n{untrusted.wrap(describe(context), 'the controls of the shared window')}"


def changes(before: ScreenContext, after: ScreenContext) -> str:
    old, new = _named(before), _named(after)
    lines = []
    if before.active_window_title != after.active_window_title:
        lines.append(f"The window title is now: {after.active_window_title}")
    for label, found in (("Appeared", [n for n in new if n not in old]),
                         ("Gone", [n for n in old if n not in new])):
        if found:
            lines.append(f"{label}: " + " | ".join(found[:SHOWN]))
    return "\n".join(lines) or "Nothing changed."
