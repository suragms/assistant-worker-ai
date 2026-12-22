"""Window arranging, and Hindi / Hinglish phrases for local commands.

Only exact phrases match, so ordinary sentences still reach the assistant. The
offline recogniser is English-only: these work typed, or through a voice service
that understands Hindi.
"""
from __future__ import annotations

import os

LAYOUTS = ("left", "right", "maximize", "minimize", "restore")

_PHRASES = {
    "left": ("snap left", "window left", "move window left", "window left karo",
             "left side karo", "baayen karo", "बाईं तरफ करो"),
    "right": ("snap right", "window right", "move window right", "window right karo",
              "right side karo", "daayen karo", "दाईं तरफ करो"),
    "maximize": ("maximize window", "maximise window", "window bada karo", "bada karo", "बड़ा करो"),
    "minimize": ("minimize window", "minimise window", "minimize karo", "window chhota karo",
                 "chhota karo", "छोटा करो"),
    "restore": ("restore window", "window wapas lao", "wapas lao", "वापस लाओ"),
}

_ALIASES = {
    "ruko": "pause", "ruk jao": "pause", "रुको": "pause",
    "band karo sab": "stop", "bas karo": "stop", "roko": "stop", "रोको": "stop", "बस करो": "stop",
    "jaari rakho": "continue", "aage badho": "continue", "जारी रखो": "continue",
    "downloads kholo": "open downloads", "डाउनलोड खोलो": "open downloads",
    "documents kholo": "open documents", "दस्तावेज़ खोलो": "open documents",
}


def normalize(text: str) -> str:
    command = " ".join(text.strip().lower().rstrip(".!?।").split())
    return _ALIASES.get(command, command)


def layout_for(text: str) -> str | None:
    command = normalize(text)
    return next((layout for layout, phrases in _PHRASES.items() if command in phrases), None)


def _target_window():
    """The front-most titled window that is not ours."""
    import win32con
    import win32gui
    import win32process
    handle = win32gui.GetForegroundWindow()
    while handle:
        if (win32gui.IsWindowVisible(handle) and win32gui.GetWindowText(handle)
                and not win32gui.GetWindowLong(handle, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW
                and win32process.GetWindowThreadProcessId(handle)[1] != os.getpid()
                and win32gui.GetClassName(handle) not in ("Shell_TrayWnd", "Progman", "WorkerW")):
            return handle
        handle = win32gui.GetWindow(handle, win32con.GW_HWNDNEXT)
    return None


def arrange(layout: str) -> str:
    """Move or resize the current window. Never closes anything."""
    if layout not in LAYOUTS:
        return "Unknown window layout."
    if os.name != "nt":
        return "Window arranging is available on Windows only."
    import win32api
    import win32con
    import win32gui
    handle = _target_window()
    if not handle:
        return "I could not find a window to arrange."
    title = win32gui.GetWindowText(handle)[:60]
    try:
        if layout in ("maximize", "minimize", "restore"):
            win32gui.ShowWindow(handle, {"maximize": win32con.SW_MAXIMIZE,
                                         "minimize": win32con.SW_MINIMIZE,
                                         "restore": win32con.SW_RESTORE}[layout])
        else:
            win32gui.ShowWindow(handle, win32con.SW_RESTORE)
            monitor = win32api.MonitorFromWindow(handle, win32con.MONITOR_DEFAULTTONEAREST)
            left, top, right, bottom = win32api.GetMonitorInfo(monitor)["Work"]
            width = (right - left) // 2
            x = left if layout == "left" else right - width
            win32gui.MoveWindow(handle, x, top, width, bottom - top, True)
    except win32gui.error:
        return f"Windows did not allow arranging '{title}'."
    return f"Asked Windows to {layout if layout in ('maximize', 'minimize', 'restore') else 'snap ' + layout} '{title}'."
