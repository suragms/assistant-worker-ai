"""One demand-loaded local recognizer and one owned microphone worker.

The worker also owns SAPI speech so COM/speech resources stay on their creator
thread. Microphone callbacks only copy into a bounded queue, never infer or wait.
"""
from __future__ import annotations

from core import languages
import queue
import threading
import time


class OfflineVoiceService:
    def __init__(self, manager, on_text, on_status, can_listen, on_level=lambda level: None,
                 on_audio=lambda pcm: None, on_speaking=lambda speaking: None):
        self.manager, self.on_text, self.on_status = manager, on_text, on_status
        self.can_listen, self.on_level, self.on_audio = can_listen, on_level, on_audio
        self.on_speaking = on_speaking
        self.audio = queue.Queue(maxsize=32)
        self.speech = queue.Queue(maxsize=64)
        self._stop = threading.Event()
        self._thread = None
        self._lock = threading.Lock()
        self.recognizer = None
        self._speaking = False
        self._quiet_until = 0.
        self._elsewhere_until = 0.  # until then another microphone is in use
        self._input_generation = object()

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="offline-voice")
            self._thread.start()

    def stop(self):
        self._stop.set()
        self.cancel_speech()

    def cancel_speech(self):
        self._input_generation = object()
        self._clear_audio()
        self.manager.cancel_speech()
        while not self.speech.empty():
            try:
                self.speech.get_nowait()
            except queue.Empty:
                break

    def join(self, timeout=2):
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout)
        return not (self._thread and self._thread.is_alive())

    def speak(self, text, volume=100):
        self.start()
        try:
            self.speech.put_nowait((text, volume))
            return True
        except queue.Full:
            self.on_status("I am still speaking, so this answer is only written here.")
            return False

    def _callback(self, indata, frames, timing, status):
        if self._stop.is_set():
            return
        self.on_audio(indata)
        if not self._elsewhere() and self.can_listen():
            self._take(bytes(indata))

    def hear(self, pcm):
        """Sound from another microphone, such as a phone's. The computer's own rests meanwhile."""
        self._elsewhere_until = time.monotonic() + 1
        self._take(pcm)

    def _elsewhere(self):
        return time.monotonic() < self._elsewhere_until

    def _take(self, pcm):
        if self._speaking or time.monotonic() < self._quiet_until:
            return
        try:
            self.audio.put_nowait(pcm)
        except queue.Full:
            pass  # Bounded latency under overload; no callback blocking.

    def _run(self):
        stream = None
        try:
            import numpy as np
            import sounddevice as sd
            from core import audio_devices
            from core.stt import VoskSTT, WhisperSTT
            from memory.config_manager import get_input_device, get_offline_stt_backend, get_offline_stt_model
            from core.paths import MODELS_DIR
            backend = get_offline_stt_backend()
            heard = languages.resolved(languages.LISTEN)
            # Offline mode must never download a model implicitly.
            missing = "Its speech model is missing. Download one in the settings under Offline voice and models."
            if backend == "vosk":
                # The Vosk model only knows English: Malayalam would come out as English words it never was.
                if heard == "ml":
                    raise RuntimeError("The offline Vosk model only understands English. For Malayalam, choose "
                                       "a Whisper model under Offline voice and models, or use Gemini Live")
                model = MODELS_DIR / "vosk-model-small-en-us-0.15"
                if not (model / "am" / "final.mdl").is_file():
                    raise RuntimeError(missing)
                self.recognizer = VoskSTT(str(model))
            else:
                name = get_offline_stt_model()
                if not (MODELS_DIR / name / "model.bin").is_file():
                    raise RuntimeError(missing)
                self.recognizer = WhisperSTT(name.removeprefix("whisper-"), language=heard, local_files_only=True)
            if self._stop.is_set():
                return
            stream = sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1024,
                                       device=audio_devices.resolve(get_input_device(), "input"), callback=self._callback)
            stream.start()
            self.on_status(f"SYS: Offline microphone ready ({backend}).")
            chunks, silent_blocks, voiced = [], 0, False
            last_generation = self._input_generation
            while not self._stop.is_set():
                generation = self._input_generation
                if generation is not last_generation:
                    reset = getattr(self.recognizer, "reset", None)
                    if callable(reset):
                        reset()
                    chunks, silent_blocks, voiced = [], 0, False
                    last_generation = generation
                try:
                    text, volume = self.speech.get_nowait()
                except queue.Empty:
                    pass
                else:
                    self._speak(text, volume)
                    self._clear_audio()
                try:
                    pcm = self.audio.get(timeout=.1)
                except queue.Empty:
                    continue
                if not (self._elsewhere() or self.can_listen()) or generation is not self._input_generation:
                    chunks, silent_blocks, voiced = [], 0, False
                    self._clear_audio()
                    continue
                samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
                rms = float(np.sqrt(np.mean(samples * samples)))
                self.on_level(min(1., rms * 12))
                if backend == "vosk":
                    text, final = self.recognizer.process_chunk(pcm)
                    if final and text.strip() and generation is self._input_generation and not self._stop.is_set():
                        self.on_text(text.strip())
                    continue
                voiced = voiced or rms > .008
                if voiced:
                    chunks.append(samples)
                silent_blocks = silent_blocks + 1 if rms <= .008 else 0
                if chunks and (silent_blocks >= 10 or len(chunks) >= 156):
                    text = self.recognizer.transcribe(np.concatenate(chunks))
                    chunks, silent_blocks, voiced = [], 0, False
                    if text.strip() and generation is self._input_generation and not self._stop.is_set():
                        self.on_text(text.strip())
        except Exception as exc:
            if stream is not None:
                stream.stop()
                stream.close()
                stream = None
            hint = " Install requirements-offline.txt." if isinstance(exc, ImportError) else ""
            self.on_status(f"ERR: I cannot listen offline. {str(exc).rstrip('.')}.{hint} Typing works.")
            # Still service explicit spoken responses when the microphone/model
            # is unavailable; no repeated model-loading loop.
            while not self._stop.is_set():
                try:
                    text, volume = self.speech.get(timeout=.1)
                except queue.Empty:
                    continue
                self._speak(text, volume)
        finally:
            if stream is not None:
                stream.stop()
                stream.close()
            if self.recognizer is not None:
                self.recognizer.close()
                self.recognizer = None
            self._clear_audio()
            while not self.speech.empty():
                try:
                    self.speech.get_nowait()
                except queue.Empty:
                    break
            self.manager.release_tts()

    def _clear_audio(self):
        while True:
            try:
                self.audio.get_nowait()
            except queue.Empty:
                return

    def _speak(self, text, volume):
        self._speaking = True
        self.on_speaking(True)
        try:
            self.manager.speak(text, volume)
        finally:
            self._speaking = False
            self.on_speaking(False)
            self._quiet_until = time.monotonic() + .3
            self._clear_audio()
