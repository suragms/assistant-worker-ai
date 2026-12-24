"""Keys, mouse clicks and the clipboard for verified desktop actions (Windows only at run time)."""
from __future__ import annotations

import re
import time

TERMINALS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "openconsole.exe"}

_KEYS = {"enter": "ENTER", "return": "ENTER", "tab": "TAB", "escape": "ESC", "esc": "ESC", "space": "SPACE",
         "backspace": "BACKSPACE", "delete": "DELETE", "del": "DELETE", "insert": "INSERT", "home": "HOME",
         "end": "END", "page up": "PGUP", "pageup": "PGUP", "page down": "PGDN", "pagedown": "PGDN",
         "up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT", **{f"f{n}": f"F{n}" for n in range(1, 13)}}
_MODIFIERS = {"ctrl": "^", "control": "^", "alt": "%", "shift": "+"}
# These have their own checked actions, or leave the approved window.
_REFUSED = {"^c": "Use Copy.", "^x": "Cutting is not supported; use Copy.", "^v": "Use Paste.",
            "%{F4}": "Use CloseApplication.", "%{TAB}": "Use FocusWindow.", "%{ESC}": "Use FocusWindow.",
            "^{ESC}": "The Start menu is outside the shared window."}


def sequence(kind: str, target: str) -> str:
    """'ctrl+shift+s' -> the key sender's notation. Raises ValueError for anything not allowed."""
    *held, key = [" ".join(part.split()) for part in str(target).lower().split("+")]
    if kind == "PressKey" and held:
        raise ValueError("PressKey takes one key. Use Hotkey for a combination.")
    if kind == "Hotkey" and not held:
        raise ValueError("Hotkey needs a combination such as ctrl+s.")
    if len(set(held)) != len(held) or any(name not in _MODIFIERS for name in held):
        raise ValueError("Shortcuts can use ctrl, alt and shift.")
    if key in _KEYS:
        sent = "{" + _KEYS[key] + "}"
    elif re.fullmatch(r"[a-z0-9]", key):
        sent = key
    else:
        raise ValueError(f"'{key}' is not a supported key.")
    marks = {_MODIFIERS[name] for name in held}
    sent = "".join(mark for mark in "^%+" if mark in marks) + sent
    if sent.replace("+", "") in _REFUSED:
        raise ValueError(_REFUSED[sent.replace("+", "")])
    return sent


def send(keys: str) -> None:
    from pywinauto.keyboard import send_keys
    send_keys(keys)


def click(point: tuple, button: str = "left", times: int = 1) -> None:
    import win32api
    import win32con
    down, up = ((win32con.MOUSEEVENTF_RIGHTDOWN, win32con.MOUSEEVENTF_RIGHTUP) if button == "right"
                else (win32con.MOUSEEVENTF_LEFTDOWN, win32con.MOUSEEVENTF_LEFTUP))
    win32api.SetCursorPos(point)
    for number in range(times):
        if number:
            time.sleep(.03)  # clicks with the same time stamp count as two single clicks
        win32api.mouse_event(down, 0, 0)
        time.sleep(.02)
        win32api.mouse_event(up, 0, 0)


def clipboard_stamp() -> int:
    """Changes whenever anything is copied."""
    import win32clipboard
    return win32clipboard.GetClipboardSequenceNumber()


def _with_clipboard(work):
    import win32clipboard
    for attempt in range(5):  # another program may hold it for a moment
        try:
            win32clipboard.OpenClipboard()
            break
        except win32clipboard.error:
            if attempt == 4:
                raise RuntimeError("The clipboard is in use by another program.") from None
            time.sleep(.05)
    try:
        return work(win32clipboard)
    finally:
        win32clipboard.CloseClipboard()


def clipboard_text() -> str:
    def read(clip):
        return clip.GetClipboardData(clip.CF_UNICODETEXT) if clip.IsClipboardFormatAvailable(clip.CF_UNICODETEXT) else ""
    return _with_clipboard(read)


def set_clipboard(text: str) -> None:
    if not text:
        raise ValueError("That control has no text to copy.")

    def write(clip):
        clip.EmptyClipboard()
        clip.SetClipboardData(clip.CF_UNICODETEXT, text)
    _with_clipboard(write)


def plain(text: str) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
