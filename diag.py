"""Temporary: which fix stops the crash at exit."""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
PATCH = {}
CODE = '''
import sys, faulthandler
faulthandler.enable()
{patch}
import main
from core.paths import FACE_MODEL_PATH
ui = main.AssistantWorkerUI(str(FACE_MODEL_PATH))
runtime = main.AssistantWorkerLive(ui)
runtime.stop()
ui._win._agent_controls.shutdown()
ui._win._tray.hide()
{tail}
'''
def run(patch, where=".", tail=""):
    r = subprocess.run([sys.executable, "-c", CODE.format(patch=patch, tail=tail)], cwd=where, capture_output=True, text=True, errors="replace")
    if r.returncode not in (0, 3221225477): print(r.stderr[-600:])
    return r.returncode
BASE = "import widgets.agent_controls as a\n"
CLEAR = BASE + "old = a.AgentControls.shutdown\ndef new(self):\n  old(self)\n  self.panel.setStyleSheet('')\na.AgentControls.shutdown = new\n"
EACH = BASE + ("real = a.sheet\nn = [0]\ndef s():\n  n[0] += 1\n  return '' if n[0] == 1 else real()\na.sheet = s\nmake = a.button\n"
               "def b(*x, **k):\n  w = make(*x, **k)\n  w.setStyleSheet(real())\n  return w\na.button = b\n")
jobs = [("head", ""), ("cleared at shutdown", CLEAR), ("styled one by one", EACH)]
with ThreadPoolExecutor(4) as pool:
    for name, patch in jobs:
        codes = list(pool.map(lambda _: run(patch), range(40)))
        print(f"{name:35} crashes {sum(c != 0 for c in codes)}/40", flush=True)
