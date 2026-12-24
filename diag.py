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
import glob, os
open("crash.py", "w").write(CODE.format(patch="", tail=""))
cdb = glob.glob(r"C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe")
print("cdb", cdb, flush=True)
if cdb:
    open("cmd.txt", "w").write('sxd -c "" av\nsxe -c "!analyze -v;.echo STACK;kn 60;~*kn 12;q" -c2 "kn 60;q" av\ng\nq\n')
    def debug(_):
        try:
            r = subprocess.run([cdb[0], "-G", "-cf", "cmd.txt", sys.executable, "crash.py"], capture_output=True, text=True, errors="replace", timeout=100)
        except subprocess.TimeoutExpired:
            return "timeout"
        return r.stdout
    with ThreadPoolExecutor(4) as pool:
        out = list(pool.map(debug, range(16)))
    hits = [o for o in out if "STACK" in o.replace(".echo STACK", "")]
    print("debugged", len(out), "stopped at a fault", len(hits), "timeouts", out.count("timeout"), flush=True)
    for o in hits[:3]:
        t = o[o.rindex("Access violation") if "Access violation" in o else -9000:]
        print("-" * 30); print("\n".join(l for l in t.splitlines() if "ModLoad" not in l)[:9000], flush=True)
    if not hits: print(out[0][-3000:])
REAL = "sys.stdout.flush()\nfrom PyQt6.QtCore import QTimer\nfrom PyQt6.QtWidgets import QApplication\nQTimer.singleShot(300, QApplication.instance().quit)\nQApplication.instance().exec()"
WIN = "from PyQt6 import sip\nsip.delete(ui._win)"
with ThreadPoolExecutor(4) as pool:
    for name, tail in (("head", ""), ("after a normal event loop", REAL), ("window deleted first", WIN)):
        codes = list(pool.map(lambda _: run("", ".", tail), range(40)))
        print(f"{name:35} crashes {sum(c != 0 for c in codes)}/40", flush=True)
