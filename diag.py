"""Temporary: which part of live control crashes at exit."""
import os, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
PATCH = {
 "head": "",
 "no-pointer": "import widgets.agent_controls as a\nfrom PyQt6.QtCore import QObject\nclass P(QObject):\n  def hide(self): pass\na.AgentPointer = P\n",
 "no-board": "import widgets.agent_controls as a\nclass B:\n  def __init__(self, w): pass\n  def clear(self): pass\na.MarkBoard = B\n",
 "no-key": "import widgets.agent_controls as a\nclass K:\n  def __init__(self, *x): pass\n  def start(self): return 'global'\n  def stop(self): pass\na.PushToTalk = K\n",
 "no-sheet": "import widgets.agent_controls as a\nreal=a.sheet\nn=[0]\ndef s():\n  n[0]+=1\n  return '' if n[0]==1 else real()\na.sheet = s\n",
 "no-planner-button": "import widgets.window_header as h\n",
}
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
jobs = [(n, p, ".", "") for n, p in PATCH.items()]
jobs += [("main", "", "base", ""), ("planner-commit", "", "planner", ""),
         ("head, tools deleted", "", ".", "from PyQt6 import sip\nc = ui._win._agent_controls\nfor w in (c.pointer, c.floating, c.highlight, c.command_bar, *c.marks._overlays): sip.delete(w)"),
         ("head, app quits as the real app", "", ".", "sys.stdout.flush()\nfrom PyQt6.QtCore import QTimer\nfrom PyQt6.QtWidgets import QApplication\nQTimer.singleShot(300, QApplication.instance().quit)\nsys.exit(QApplication.instance().exec())")]
with ThreadPoolExecutor(3) as pool:
    for name, patch, where, tail in jobs:
        codes = list(pool.map(lambda _: run(patch, where, tail), range(12)))
        print(f"{name:35} crashes {sum(c != 0 for c in codes)}/12", flush=True)
