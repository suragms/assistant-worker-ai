"""Shared services of the assistant."""
import sys

# COM threading mode for every library in this process: single-threaded, which Qt and each
# CoInitialize() here use. Left to choose, pywinauto takes the multithreaded one, and
# comtypes then fails to load on a thread that already has the other ("Cannot change
# thread mode after it is set"). This has to run before pythoncom, comtypes or pywinauto.
sys.coinit_flags = 2
