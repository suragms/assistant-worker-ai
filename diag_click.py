"""Temporary: what a synthetic double click looks like to a real window."""
import os, re, subprocess, sys, time
sys.path.insert(0, ".")
src = open("tests/test_windows_actions.py", encoding="utf-8").read()
TITLE = "Assistant Worker action fixture"
fx = src.split("FIXTURE = f'''")[1].split("'''")[0].replace("{TITLE}", TITLE)
fx = fx.replace("app.exec()", '''
from PyQt6.QtCore import QObject, QEvent
import time
class Log(QObject):
    def eventFilter(self, o, e):
        if e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick, QEvent.Type.ContextMenu):
            open("ev.txt", "a").write(f"{time.monotonic():.3f} {type(o).__name__} {e.type().name} {e.globalPos() if e.type()==QEvent.Type.ContextMenu else e.globalPosition()}\\\\n")
        return False
log = Log(); app.installEventFilter(log)
open("ev.txt", "a").write(f"interval {app.doubleClickInterval()}\\\\n")
app.exec()''')
open("fx.py", "w", encoding="utf-8").write(fx)
import win32api, win32con, win32gui
from core import input_keys
from core.screen_context import ScreenScope, PrivacyPolicy
from core.windows_context import WindowsContextProvider
def slow(gap):
    def click(point):
        win32api.SetCursorPos(point); time.sleep(.05)
        for _ in range(2):
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0); time.sleep(gap)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0); time.sleep(gap)
    return click
def uia(point):
    pass
ways = {"as now": lambda p: input_keys.click(p, "left", 2), "gap 10ms": slow(.01), "gap 40ms": slow(.04),
        "right": lambda p: input_keys.click(p, "right")}
for name, way in ways.items():
    if os.path.exists("ev.txt"): os.remove("ev.txt")
    p = subprocess.Popen([sys.executable, "fx.py"])
    for _ in range(100):
        h = win32gui.FindWindow(None, TITLE)
        if h and win32gui.GetForegroundWindow() == h: break
        time.sleep(.1)
    time.sleep(.5)
    see = lambda: WindowsContextProvider().observe(ScreenScope.WINDOW, PrivacyPolicy())
    c = see(); e = next(x for x in c.visible_elements if x.name == "Report")
    l, t, r, b = e.bounds; point = ((l + r) // 2, (t + b) // 2)
    print("==", name, e.role, e.bounds, point, "rect", win32gui.GetWindowRect(h), "screen", win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1), flush=True)
    way(point); time.sleep(1)
    after = see()
    print("cursor", win32gui.GetCursorPos(), "flags", after.privacy_flags, [(x.role, x.name) for x in after.visible_elements][:12])
    print(open("ev.txt").read(), flush=True)
    p.kill(); p.wait()
