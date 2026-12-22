"""Match a Windows monitor to its Qt screen."""
from PyQt6.QtWidgets import QApplication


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
