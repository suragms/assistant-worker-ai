"""Exercise actual UI/runtime sessions with explicit synthetic audio fixtures.

Cloud transport/configuration/receive/playback tasks are real. No microphone is
opened: cloud input is silent and requests are fixed text; playback is a paced
silent sink. Offline recognition consumes a fixed SAPI-generated time question.
Personal system prompt/memory/tools are removed from the cloud test config.
This isolates integration/lifecycle/resource behavior, not acoustic accuracy.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class SilentInput:
    instances = []

    def __init__(self, **kwargs):
        self.closed = False
        self.callback = kwargs.get("callback")
        self.instances.append(self)

    def start(self):
        return self

    def stop(self):
        pass

    def close(self):
        self.closed = True
        # The fixture keeps closed streams for assertions; do not retain their
        # runtime callback owners after close as real stream disposal would not.
        self.callback = None

    def __enter__(self):
        return self.start()

    def __exit__(self, *args):
        self.close()


class SilentOutput(SilentInput):
    instances = []
    latency = .05

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bytes_written = 0

    def write(self, payload):
        self.bytes_written += len(payload)
        time.sleep(len(payload) / 48000)

    def abort(self):
        pass


class PhraseInput(SilentInput):
    instances = []
    payload = b""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.stopped = threading.Event()
        self.worker = None

    def start(self):
        if self.worker and self.worker.is_alive():
            return self
        self.worker = threading.Thread(target=self.feed, daemon=True, name="fixed-audio-fixture")
        self.worker.start()
        return self

    def feed(self):
        offset = 0
        while not self.stopped.is_set():
            chunk = self.payload[offset:offset+2048].ljust(2048, b"\0")
            offset += 2048
            self.callback(chunk, 1024, None, None)
            self.stopped.wait(.064)

    def stop(self):
        self.stopped.set()
        if self.worker and self.worker is not threading.current_thread():
            self.worker.join(1)

    def close(self):
        self.stop()
        super().close()


def prepare_phrase():
    import numpy as np
    import win32com.client
    folder = ROOT / "build" / "voice-verification"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "runtime-fixed-time-question.wav"
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    output = win32com.client.Dispatch("SAPI.SpFileStream")
    output.Format.Type = 22
    output.Open(str(path), 3)
    voice.AudioOutputStream = output
    voice.Speak("what time is it")
    output.Close()
    with wave.open(str(path), "rb") as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
        rate = wav.getframerate()
    if rate != 16000:
        pcm = np.interp(np.arange(0, len(pcm), rate/16000), np.arange(len(pcm)), pcm).astype("<i2")
    return pcm.tobytes() + bytes(32000)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", action="store_true", help="Make fixed Gemini Live requests using the saved key")
    parser.add_argument("--cycles", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--keep-native-defaults", action="store_true", help="Skip the early ECO native-thread configuration for comparison")
    args = parser.parse_args()
    if not args.keep_native_defaults:
        from core.runtime_environment import configure_native_threads
        configure_native_threads(preferred_mode="ECO")
    import psutil
    import main as application
    import core.paths
    import memory.config_manager as config
    from core.paths import FACE_MODEL_PATH
    from core.resource_governor import get_resource_governor
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    ui = application.AssistantWorkerUI(str(FACE_MODEL_PATH))
    fixed_questions = []
    ui._win._transcript_sig.connect(lambda text: fixed_questions.append(True)
        if text.strip().casefold() == "what time is it" else None)
    get_resource_governor().set_mode("ECO")
    application.get_brief_enabled = lambda: False
    application.get_push_to_talk_enabled = lambda: False
    application.get_wake_word_enabled = lambda: False
    application.audio_devices.prefetch = lambda: None
    application.audio_devices.resolve = lambda *args: None
    application.get_input_device = lambda: ""
    application.get_output_device = lambda: ""
    application.load_memory = lambda: {}
    application.sd.InputStream = SilentInput
    application.sd.RawOutputStream = SilentOutput
    core.paths.MODELS_DIR = ROOT / "build" / "voice-verification"
    PhraseInput.payload = prepare_phrase()
    config.get_offline_stt_backend = lambda: "vosk"
    config.get_input_device = lambda: ""
    proc = psutil.Process()
    report = {"python": sys.version.split()[0], "physical_ram_mib": round(psutil.virtual_memory().total/2**20, 2),
              "profile": "ECO override on physical 16 GB host; no memory constraint",
              "audio_io": "Synthetic fixed phrase/silent input and paced silent output; actual hardware tested separately",
              "personal_memory_or_microphone_uploaded": False, "cycles": []}
    report["native_thread_environment"] = {name: os.environ.get(name) for name in
        ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")}
    active = [None]
    failure = []

    def snapshot():
        memory = proc.memory_info()
        return {"rss_mib": round(memory.rss/2**20, 3), "private_mib": round(memory.private/2**20, 3),
                "threads": proc.num_threads(), "handles": proc.num_handles(), "children": len(proc.children(recursive=True))}

    async def exercise(mode, cycle):
        application.get_voice_mode = lambda: mode
        runtime = application.AssistantWorkerLive(ui)
        runtime._briefing_done = True
        active[0] = runtime
        received = []
        outputs_before = len(SilentOutput.instances)
        inputs_before = len(SilentInput.instances)
        raw_before = len(PhraseInput.instances)
        questions_before = len(fixed_questions)
        if mode == "cloud":
            original_build = runtime._build_config
            def test_config():
                value = original_build()
                value.system_instruction = "This is a fixed integration test. Reply only with the word ready."
                value.tools = []
                return value
            runtime._build_config = test_config
        else:
            application.sd.RawInputStream = PhraseInput
            runtime._offline_mgr.speak = lambda text, volume=100, rate=1: received.append(True)
        task = asyncio.create_task(runtime.run())
        row = {"mode": mode, "cycle": cycle, "before": snapshot(), "status": "timed_out"}
        peaks = [row["before"]["rss_mib"]]
        try:
            deadline = time.monotonic() + 45
            sent = False
            while time.monotonic() < deadline:
                if mode == "cloud" and runtime.session and not sent:
                    await runtime.session.send_client_content(turns={"role": "user", "parts": [{"text": "Say ready."}]}, turn_complete=True)
                    sent = True
                peaks.append(snapshot()["rss_mib"])
                complete = received if mode == "offline" else any(output.bytes_written > 0 for output in SilentOutput.instances[outputs_before:])
                if complete:
                    row["status"] = "passed"
                    # Give the actual playback task time to consume its bounded queue.
                    await asyncio.sleep(1)
                    peaks.append(snapshot()["rss_mib"])
                    break
                if task.done():
                    row["status"] = "runtime_exited"
                    break
                await asyncio.sleep(.05)
            row["active"] = snapshot()
            row["peak_rss_mib"] = max(peaks + [row["active"]["rss_mib"]])
            row["audio_bytes_played"] = sum(output.bytes_written for output in SilentOutput.instances[outputs_before:])
            row["offline_reply_completed"] = bool(received)
            row["offline_fixed_phrase_recognized"] = mode != "offline" or len(fixed_questions) > questions_before
            if not row["offline_fixed_phrase_recognized"] and row["status"] == "passed":
                row["status"] = "recognition_mismatch"
            row["tuning_retained"] = runtime._tuned_live
        finally:
            runtime.stop()
            try:
                await asyncio.wait_for(task, 5)
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                row["shutdown_exception_type"] = type(exc).__name__
            row["streams_closed"] = all(stream.closed for stream in
                SilentInput.instances[inputs_before:] + SilentOutput.instances[outputs_before:] + PhraseInput.instances[raw_before:])
            active[0] = None
        return row

    def runner():
        try:
            # Keep any provider diagnostics out of shareable output/config reports.
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                for mode in (["cloud", "offline"] if args.cloud else ["offline"]):
                    for cycle in range(1, args.cycles+1):
                        row = asyncio.run(exercise(mode, cycle))
                        time.sleep(.15)
                        row["after_loop_closed"] = snapshot()
                        report["cycles"].append(row)
                        if row["status"] != "passed":
                            break
        except BaseException as exc:
            failure.append(type(exc).__name__)
        finally:
            report["failure_types"] = failure
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    thread = threading.Thread(target=runner, daemon=True, name="runtime-fixture-runner")
    thread.start()
    watchdog = QTimer()
    def check_finished():
        if thread.is_alive():
            return
        watchdog.stop()
        ui._win._agent_controls.shutdown()
        ui._win._tray.hide()
        app.quit()
    watchdog.timeout.connect(check_finished)
    watchdog.start(100)
    app.exec()
    print(json.dumps({"failure_types": failure, "sessions": len(report["cycles"]),
        "statuses": [row["status"] for row in report["cycles"]]}, indent=2))
    if failure or any(row["status"] != "passed" or not row["streams_closed"]
                      or row.get("shutdown_exception_type") for row in report["cycles"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
