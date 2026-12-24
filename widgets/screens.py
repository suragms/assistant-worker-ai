"""Match a Windows monitor to its Qt screen."""
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtWidgets import QApplication


def hide_from_capture(widget):
    """Leave a window out of screen pictures, so the assistant never looks at itself."""
    try:
        import ctypes
        ctypes.windll.user32.SetWindowDisplayAffinity(int(widget.winId()), 0x11)
    except Exception:
        pass  # Windows older than 10 version 2004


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
