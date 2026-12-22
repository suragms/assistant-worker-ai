"""Repeatable Windows source UI/startup benchmark; never opens audio or cloud.

CPU uses process CPU seconds / wall seconds (one core = 100%). Qt's event loop
runs throughout each state. Listening/speaking are explicitly UI simulations.
No screenshots, transcripts, configuration values or credentials are recorded.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def worker(seconds, output, vosk_model=None, vosk_cycles=5, profile=None):
    import psutil
    if profile:
        from core.runtime_environment import configure_native_threads
        configure_native_threads(preferred_mode=profile)
    start = time.perf_counter()
    import main
    imported = time.perf_counter()
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    from core.paths import FACE_MODEL_PATH
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    ui = main.AssistantWorkerUI(str(FACE_MODEL_PATH))
    runtime = main.AssistantWorkerLive(ui)
    if profile:
        from core.resource_governor import get_resource_governor
        get_resource_governor().set_mode(profile)
    constructed = time.perf_counter()
    proc = psutil.Process()
    win = ui._win
    states = {}
    model_runs = []
    recognizer = None
    model_pool = None
    phases = iter([
        ("visible_idle", lambda: (win.showNormal(), win._apply_state("READY"))),
        ("listening_ui_simulation", lambda: win._apply_state("LISTENING")),
        ("speaking_ui_simulation", lambda: win._apply_state("SPEAKING")),
        ("minimized", win.showMinimized),
        ("tray_hidden", win.hide),
        ("restored_idle", lambda: (win.showNormal(), win._apply_state("READY"))),
    ])
    def metric():
        from core.resource_governor import get_resource_governor
        policy = get_resource_governor().get_effective_policy()
        mem = proc.memory_info()
        return {"rss_mib": round(mem.rss / 2**20, 3),
                "private_mib": round(mem.private / 2**20, 3) if hasattr(mem, "private") else None,
                "threads": proc.num_threads(),
                "handles": proc.num_handles() if hasattr(proc, "num_handles") else None,
                "children": len(proc.children(recursive=True)),
                "active_qt_timers": sum(t.isActive() for t in win.findChildren(QTimer)),
                "effective_profile": policy.effective_mode.value, "pressure": policy.pressure.value}
    def next_phase():
        try:
            name, action = next(phases)
        except StopIteration:
            if vosk_model and len(model_runs) < vosk_cycles:
                load_model()
            else:
                finish()
            return
        action()
        # Allow show/minimize events and delayed startup work to settle.
        QTimer.singleShot(300, lambda: begin(name))
    def begin(name):
        before = proc.cpu_times()
        wall = time.perf_counter()
        def end():
            after = proc.cpu_times()
            elapsed = time.perf_counter() - wall
            states[name] = {**metric(), "duration_seconds": round(elapsed, 3),
                           "cpu_percent_one_core": round(100 * (after.user + after.system - before.user - before.system) / elapsed, 3)}
            next_phase()
        QTimer.singleShot(int(seconds * 1000), end)
    def load_model():
        nonlocal model_pool
        from concurrent.futures import ThreadPoolExecutor
        if model_pool is None:
            model_pool = ThreadPoolExecutor(max_workers=1)
        def load():
            from core.stt import VoskSTT
            return VoskSTT(str(vosk_model))
        started = time.perf_counter()
        future = model_pool.submit(load)
        check_timer = QTimer(win)
        def poll():
            nonlocal recognizer
            if not future.done():
                return
            check_timer.stop()
            check_timer.timeout.disconnect()
            check_timer.deleteLater()
            recognizer = future.result()
            loaded = metric()
            loaded["load_seconds"] = round(time.perf_counter()-started, 3)
            def release():
                nonlocal recognizer
                recognizer.close()
                recognizer = None
                loaded["after_release"] = metric()
                model_runs.append(loaded)
                next_phase()
            QTimer.singleShot(int(seconds*1000), release)
        check_timer.timeout.connect(poll)
        check_timer.start(100)
    def finish():
        optional = [m for m in ("google.genai", "cv2", "playwright.async_api", "torch", "vosk", "faster_whisper", "pyttsx3", "fastapi", "PyQt6.QtMultimediaWidgets") if m in sys.modules]
        report = {"timestamp_utc": datetime.now(timezone.utc).isoformat(),
                  "platform": platform.platform(), "python": sys.version.split()[0],
                  "physical_ram_mib": round(psutil.virtual_memory().total / 2**20, 2),
                  "logical_cpus": psutil.cpu_count(), "constrained_memory": False,
                  "requested_profile_override": profile,
                  "scope": "Source imports, UI and runtime constructor; no actual voice, network, screen capture or browser session",
                  "import_seconds": round(imported-start, 3),
                  "constructor_seconds": round(constructed-imported, 3),
                  "optional_modules_loaded": optional, "states": states,
                  "vosk_ui_load_release_cycles": model_runs,
                  "available_ram_mib_at_finish": round(psutil.virtual_memory().available / 2**20, 2)}
        if model_pool:
            model_pool.shutdown(wait=True)
        runtime.stop()
        win._agent_controls.shutdown()
        win._tray.hide()
        win.hide()
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        app.quit()
    QTimer.singleShot(0, next_phase)
    app.exec()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=3)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--vosk-model", type=Path)
    parser.add_argument("--vosk-cycles", type=int, default=5)
    parser.add_argument("--profile", choices=["ECO", "BALANCED", "PERFORMANCE"])
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.worker:
        worker(args.seconds, args.output, args.vosk_model, args.vosk_cycles, args.profile)
        return
    runs = []
    for i in range(args.repeat):
        path = args.output.with_name(f"{args.output.stem}-run{i+1}.json")
        command = [sys.executable, __file__, "--worker", "--seconds", str(args.seconds), "--output", str(path)]
        if args.vosk_model:
            command += ["--vosk-model", str(args.vosk_model.resolve()), "--vosk-cycles", str(args.vosk_cycles)]
        if args.profile:
            command += ["--profile", args.profile]
        subprocess.run(command, cwd=ROOT, check=True, timeout=180)
        runs.append(json.loads(path.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps({"method": "Independent fresh processes; real Qt event loop; UI voice states simulated", "runs": runs}, indent=2), encoding="utf-8")
    print(f"Saved {len(runs)} actual runs to {args.output}")


if __name__ == "__main__":
    main()
