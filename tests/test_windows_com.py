"""Windows COM: every library in this process must ask for the same threading mode."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# The app's own order: the tools are loaded at start (send2trash brings pythoncom with it),
# and the screen is read later, from a worker thread.
READ_THE_SCREEN = """
import sys, threading
import core
import actions.file_controller
from core.windows_context import com_thread

failures = []

def read():
    try:
        with com_thread():
            from pywinauto import Desktop
            Desktop(backend="uia").windows()
    except Exception as error:
        failures.append(repr(error))

worker = threading.Thread(target=read)
worker.start()
worker.join()
print(failures)
sys.exit(1 if failures else 0)
"""


def run(code):
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)


def test_the_app_names_its_com_mode_before_any_library_picks_one():
    """2 is the single-threaded apartment, which Qt and every CoInitialize() here use."""
    result = run("import sys, core; print(getattr(sys, 'coinit_flags', None))")
    assert result.stdout.strip() == "2", result.stdout + result.stderr


@pytest.mark.skipif(os.name != "nt", reason="COM is Windows only")
def test_the_screen_can_be_read_after_the_tools_were_loaded():
    result = run(READ_THE_SCREEN)
    assert result.returncode == 0, result.stdout + result.stderr
