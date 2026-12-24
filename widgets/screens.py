"""Windows on the desktop: where they are, and how to draw above them in the right place."""
import os

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtWidgets import QApplication

# A window that lies above every app without ever taking a click or the keyboard.
OVERLAY = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
           Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus)


def hide_from_capture(widget):
    """Leave a window out of screen pictures, so the assistant never looks at itself."""
    try:
        import ctypes
        ctypes.windll.user32.SetWindowDisplayAffinity(int(widget.winId()), 0x11)
    except Exception:
        pass  # Windows older than 10 version 2004


def in_front(handle):
    """Where a window of another app is, or None once it is closed, minimized or behind another app."""
    import win32gui
    import win32process
    if not win32gui.IsWindow(handle) or win32gui.IsIconic(handle):
        return None
    front = win32gui.GetForegroundWindow()
    if front and front != handle and win32process.GetWindowThreadProcessId(front)[1] != os.getpid():
        return None
    return win32gui.GetWindowRect(handle)


def visible_edges(handle):
    """The edges a person sees. A window's own rectangle has an invisible border to grab it by."""
    import ctypes
    from ctypes import wintypes
    try:
        edges = wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(  # 9: DWMWA_EXTENDED_FRAME_BOUNDS
                wintypes.HWND(handle), 9, ctypes.byref(edges), ctypes.sizeof(edges)) == 0:
            return edges.left, edges.top, edges.right, edges.bottom
    except (AttributeError, OSError):
        pass
    import win32gui
    return win32gui.GetWindowRect(handle)


def screen_for(info):
    """The Qt screen for a win32 GetMonitorInfo result, or None if unsure.

    Qt may name a screen after its model ("LEN140WUXGA") instead of the Windows device
    ("\\\\.\\DISPLAY1"), so compare position and size. Qt keeps a monitor's physical
    origin and scales only its size.
    """
    left, top, right, bottom = info["Monitor"]
    for screen in QApplication.screens():
        area, ratio = screen.geometry(), screen.devicePixelRatio()
        if (area.left(), area.top()) == (left, top) and abs(area.width() * ratio - (right - left)) <= 2 \
                and abs(area.height() * ratio - (bottom - top)) <= 2:
            return screen
    return next((screen for screen in QApplication.screens() if screen.name() == info["Device"]), None)


class Placement:
    """Converts physical screen pixels to one monitor's Qt coordinates."""

    def __init__(self, screen, monitor):
        geometry = screen.geometry()
        self._corner, self._ratio = monitor, screen.devicePixelRatio()
        self.origin = QPointF(geometry.topLeft())
        self.area = QRectF(0, 0, geometry.width(), geometry.height())

    @classmethod
    def of(cls, bounds):
        """The monitor under `bounds`, or None if it cannot be matched with certainty."""
        import win32api
        info = win32api.GetMonitorInfo(win32api.MonitorFromRect(tuple(int(v) for v in bounds)))
        screen = screen_for(info)
        return cls(screen, info["Monitor"]) if screen is not None else None

    def local(self, x, y):
        """Relative to the monitor's own corner."""
        return QPointF((x - self._corner[0]) / self._ratio, (y - self._corner[1]) / self._ratio)

    def rect(self, bounds):
        """`bounds` on the Qt desktop."""
        return QRectF(self.local(*bounds[:2]), self.local(*bounds[2:])).translated(self.origin)
