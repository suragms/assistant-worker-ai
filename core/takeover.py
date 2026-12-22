"""Physical mouse or keyboard input pauses automation; Esc twice stops it.

The low-level hooks are installed only while the agent is acting, so an idle
assistant adds nothing to the system's input path. Injected input (the agent's
own) is ignored.
"""
from __future__ import annotations

import logging
import platform
import threading
import time

logger = logging.getLogger("assistant.takeover")

VK_ESCAPE = 0x1B


class TakeoverDetector:
    """Pure decision logic: each event returns "pause", "stop" or None."""

    DOUBLE_ESC_SECONDS = 0.6
    GRACE_SECONDS = 1.0     # the hand is still on the mouse after clicking Confirm
    MOVE_PIXELS = 40        # ignore a knocked desk

    def __init__(self):
        self.acting = False
        self.arm(0.0)

    def arm(self, now: float):
        self._armed_at = now
        self._origin = None
        self._last_esc = None

    def set_acting(self, acting: bool):
        """While the agent moves the pointer, pointer movement proves nothing."""
        self.acting = acting
        self._origin = None

    def key(self, vk: int, injected: bool, now: float):
        if injected:
            return None
        if vk == VK_ESCAPE:
            if self._last_esc is not None and now - self._last_esc <= self.DOUBLE_ESC_SECONDS:
                return "stop"
            self._last_esc = now
        return "pause"

    def mouse(self, x: int, y: int, button: bool, injected: bool, now: float):
        if injected:
            return None
        if button:
            return "pause"
        if self.acting or now - self._armed_at < self.GRACE_SECONDS:
            return None
        if self._origin is None:
            self._origin = (x, y)
            return None
        if abs(x - self._origin[0]) + abs(y - self._origin[1]) > self.MOVE_PIXELS:
            self._origin = (x, y)
            return "pause"
        return None


class InputWatcher:
    """Runs the Windows hooks on their own message-loop thread. Safe to restart."""

    def __init__(self, on_pause, on_stop):
        self.detector = TakeoverDetector()
        self._on_pause = on_pause
        self._on_stop = on_stop
        self._thread = None
        self._thread_id = 0
        self._paused = False
        self._ready = threading.Event()

    def start(self):
        self.detector.arm(time.monotonic())
        self._paused = False
        if platform.system() != "Windows" or self._thread is not None:
            return
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="takeover-watch", daemon=True)
        self._thread.start()
        self._ready.wait(1.0)

    def resume(self):
        """Watch again after the user pressed Continue."""
        self.detector.arm(time.monotonic())
        self._paused = False

    def stop(self):
        thread, self._thread = self._thread, None
        if thread is None:
            return
        import ctypes
        ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
        thread.join(timeout=1.0)

    def _decide(self, decision):
        if decision == "stop":
            callback = self._on_stop
        elif decision == "pause" and not self._paused:
            self._paused = True
            callback = self._on_pause
        else:
            return
        # Windows drops hooks that answer slowly, so react on another thread.
        threading.Thread(target=callback, name="takeover-react", daemon=True).start()

    def _run(self):
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        lresult = ctypes.c_ssize_t
        hook_type = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, hook_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = lresult
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        class Keyboard(ctypes.Structure):
            _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD)]

        class Mouse(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG),
                        ("data", wintypes.DWORD), ("flags", wintypes.DWORD)]

        def on_key(code, message, data):
            if code == 0 and message in (0x0100, 0x0104):  # key down
                event = ctypes.cast(data, ctypes.POINTER(Keyboard)).contents
                self._decide(self.detector.key(event.vk, bool(event.flags & 0x10), time.monotonic()))
            return user32.CallNextHookEx(None, code, message, data)

        def on_mouse(code, message, data):
            if code == 0:
                event = ctypes.cast(data, ctypes.POINTER(Mouse)).contents
                button = message in (0x0201, 0x0204, 0x0207, 0x020A)
                self._decide(self.detector.mouse(event.x, event.y, button,
                                                 bool(event.flags & 0x01), time.monotonic()))
            return user32.CallNextHookEx(None, code, message, data)

        keyboard_proc, mouse_proc = hook_type(on_key), hook_type(on_mouse)
        message = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # create the queue
        self._thread_id = kernel32.GetCurrentThreadId()
        module = kernel32.GetModuleHandleW(None)
        hooks = [user32.SetWindowsHookExW(13, keyboard_proc, module, 0),
                 user32.SetWindowsHookExW(14, mouse_proc, module, 0)]
        self._ready.set()
        if not all(hooks):
            logger.warning("Takeover detection is unavailable; the Stop button still works.")
        try:
            while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                pass
        finally:
            for hook in hooks:
                if hook:
                    user32.UnhookWindowsHookEx(hook)
