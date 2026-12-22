"""Isolate native model lifecycle from Qt/GUI work; no microphone or cloud."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--cycles", type=int, default=30)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    import psutil
    import vosk
    from core.stt import VoskSTT
    vosk.SetLogLevel(-1)
    proc = psutil.Process()
    rows = []
    for index in range(args.cycles):
        with contextlib.redirect_stdout(io.StringIO()):
            recognizer = VoskSTT(str(args.model.resolve()))
        loaded = proc.memory_info().rss / 2**20
        recognizer.close()
        del recognizer
        rows.append({"cycle": index+1, "loaded_rss_mib": round(loaded, 3),
                     "released_rss_mib": round(proc.memory_info().rss / 2**20, 3),
                     "handles": proc.num_handles() if hasattr(proc, "num_handles") else None,
                     "threads": proc.num_threads()})
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"scope": "Actual standalone Vosk load/release; no Qt, microphone or cloud",
        "python": sys.version.split()[0], "physical_ram_mib": round(psutil.virtual_memory().total/2**20, 2),
        "cycles": rows}, indent=2), encoding="utf-8")
    print(json.dumps({"first": rows[0], "last": rows[-1]}))


if __name__ == "__main__":
    main()
