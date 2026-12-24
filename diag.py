"""Temporary: why the first look at a window is empty, and what crashes at exit."""
import subprocess, sys, time, traceback, collections
sys.path.insert(0, ".")
code = open("tests/test_windows_agent.py", encoding="utf-8").read()
fixture = code.split("write_text('''")[1].split("'''")[0]
open("fx.py", "w", encoding="utf-8").write(fixture)
import win32gui
from core.windows_context import WindowsContextProvider, com_thread
for attempt in range(2):
    p = subprocess.Popen([sys.executable, "fx.py"])
    t = time.monotonic()
    while time.monotonic() - t < 15:
        h = win32gui.FindWindow(None, "Assistant Worker UIA integration fixture")
        if h and win32gui.GetForegroundWindow() == h: break
        time.sleep(.1)
    print("window", h, "after", round(time.monotonic() - t, 2), "foreground", win32gui.GetForegroundWindow() == h, flush=True)
    for look in range(5):
        with com_thread():
            t = time.monotonic()
            from pywinauto import Desktop
            t1 = time.monotonic()
            root = Desktop(backend="uia").window(handle=h).wrapper_object()
            t2 = time.monotonic()
            errors = collections.Counter(); names = []
            stack = [root]
            while stack and time.monotonic() - t2 < 20:
                c = stack.pop(); s = time.monotonic()
                try:
                    i = c.element_info; vis = c.is_visible()
                    names.append((i.control_type, i.name[:20], vis, bool(i.element.CurrentIsPassword), round(time.monotonic() - s, 3)))
                    stack += c.children()
                except Exception:
                    errors[traceback.format_exc(limit=-1)[-200:]] += 1
            print(attempt, look, "import", round(t1-t, 2), "root", round(t2-t1, 2), "walk", round(time.monotonic()-t2, 2), names, dict(errors), flush=True)
        w = WindowsContextProvider()
        with com_thread():
            t = time.monotonic(); n = [e.name for e, _ in w.walk(root, t + 1.5)]
            print("   real walk", n, round(time.monotonic() - t, 2), flush=True)
        time.sleep(.3)
    p.kill()
