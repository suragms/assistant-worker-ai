"""Bring back the window that keys were meant for.

The question is asked in the assistant's own window, so once it has been
answered that window is in front, and keys sent then would go into it. The
window the user was in is noted when the model asks and restored before any key.
"""
from __future__ import annotations

import os
import time
from types import SimpleNamespace

# The desktop and the taskbar are not somewhere to type.
_SHELL = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})
_SETTLE_SECONDS = 0.15  # a window brought forward needs a moment to take the keyboard


def _api():
    """The window functions on Windows; None elsewhere, where there is nothing to bring back."""
    if os.name != "nt":
        return None
    import ctypes
    import win32gui
    import win32process

    def cloaked(hwnd):  # "visible" to Windows but not on screen, e.g. on another virtual desktop
        value = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 14, ctypes.byref(value),
                                                   ctypes.sizeof(value))
        return bool(value.value)

    return SimpleNamespace(
        foreground=win32gui.GetForegroundWindow,
        top=lambda: win32gui.GetTopWindow(0),
        below=lambda hwnd: win32gui.GetWindow(hwnd, 2),  # GW_HWNDNEXT
        visible=win32gui.IsWindowVisible,
        minimized=win32gui.IsIconic,
        title=win32gui.GetWindowText,
        class_name=win32gui.GetClassName,
        process=lambda hwnd: win32process.GetWindowThreadProcessId(hwnd)[1],
        tool_window=lambda hwnd: bool(win32gui.GetWindowLong(hwnd, -20) & 0x80),  # WS_EX_TOOLWINDOW
        cloaked=cloaked,
        focus=win32gui.SetForegroundWindow,
    )


def _takes_keys(api, hwnd) -> bool:
    return bool(api.visible(hwnd) and not api.minimized(hwnd) and api.title(hwnd)
                and api.process(hwnd) != os.getpid() and api.class_name(hwnd) not in _SHELL
                and not api.tool_window(hwnd) and not api.cloaked(hwnd))


def target() -> int | None:
    """The window in front, or the one behind the assistant's own."""
    api = _api()
    if api is None:
        return None
    try:
        hwnd = api.foreground()
        for _ in range(500):  # hidden helper windows can sit in between
            if not hwnd:
                break
            if _takes_keys(api, hwnd):
                return hwnd
            hwnd = api.below(hwnd)
    except Exception:  # a window can close while it is being looked at
        pass
    return None


def open_windows(limit: int = 30) -> list | None:
    """(title, minimized) for each app window, the frontmost first; None where this cannot be told."""
    api = _api()
    if api is None:
        return None
    found, hwnd = [], api.top()
    for _ in range(2000):
        if not hwnd or len(found) >= limit:
            break
        try:
            title = api.title(hwnd)
            if (title and api.visible(hwnd) and api.process(hwnd) != os.getpid()
                    and api.class_name(hwnd) not in _SHELL and not api.tool_window(hwnd) and not api.cloaked(hwnd)):
                found.append((title, bool(api.minimized(hwnd))))
            hwnd = api.below(hwnd)
        except Exception:  # a window can close while it is being looked at
            break
    return found


def restore(hwnd: int | None) -> bool:
    """Bring that window forward, and say whether it really is there to take keys."""
    api = _api()
    if api is None:
        return True
    if not hwnd:
        return False
    try:
        if api.foreground() != hwnd:
            api.focus(hwnd)
            time.sleep(_SETTLE_SECONDS)
        return api.foreground() == hwnd and not api.minimized(hwnd)
    except Exception:  # it has gone, or Windows refused
        return False
