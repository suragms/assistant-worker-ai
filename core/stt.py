"""
Speech-to-Text engines.

Whisper  – offline transcription via faster-whisper (VAD-buffered)
Vosk     – offline streaming transcription (lighter)
"""
import json
import numpy as np


class WhisperSTT:
    """Offline transcription using faster-whisper."""

    def __init__(self, model_name: str = "base", language: str | None = None, local_files_only: bool = False):
        import os
        from faster_whisper import WhisperModel
        from core.paths import MODELS_DIR

        # Check if local model directory exists in MODELS_DIR
        local_cand = MODELS_DIR / f"whisper-{model_name}"
        if not local_cand.exists():
            local_cand = MODELS_DIR / model_name
        model_target = str(local_cand) if (local_cand.exists() and (local_cand / "model.bin").exists()) else model_name

        print(f"[STT] Loading Whisper '{model_name}'…")
        # CTranslate2 is the runtime; probing availability must not load torch.
        device, compute = "cpu", "int8"
        from core.resource_governor import get_resource_governor, PerformanceMode
        policy = get_resource_governor().get_effective_policy()
        cpu_threads = 2 if policy.effective_mode == PerformanceMode.ECO else 4
        if policy.effective_mode != PerformanceMode.ECO:
            try:
                import ctranslate2
                if ctranslate2.get_cuda_device_count() > 0:
                    device, compute = "cuda", "float16"
            except (ImportError, RuntimeError):
                pass

        try:
            self._model = WhisperModel(model_target, device=device, compute_type=compute, cpu_threads=cpu_threads, num_workers=1, local_files_only=local_files_only)
        except Exception as _first_err:
            if local_files_only:
                raise
            # Offline flag set but model not cached yet → clear flags and download once.
            # Keywords cover multiple huggingface_hub error message variants across versions.
            _e = str(_first_err).lower()
            _offline_keywords = (
                "offline", "not found", "cache", "localentry",
                "does not exist", "outgoing", "local_files_only",
            )
            if any(k in _e for k in _offline_keywords):
                print(f"[STT] Whisper '{model_name}' not in local cache — downloading (one-time, internet required)…")
                os.environ.pop("HF_HUB_OFFLINE",      None)
                os.environ.pop("TRANSFORMERS_OFFLINE", None)
                os.environ.pop("HF_DATASETS_OFFLINE",  None)
                try:
                    self._model = WhisperModel(model_name, device=device, compute_type=compute, cpu_threads=cpu_threads, num_workers=1)
                except Exception as _dl_err:
                    raise RuntimeError(
                        f"Whisper '{model_name}' model download failed.\n"
                        f"Internet access is required the first time to download the speech model (~75–290 MB).\n"
                        f"After the first download it runs fully offline.\n"
                        f"Details: {_dl_err}"
                    ) from _dl_err
            else:
                raise

        self._language = None if (not language or language.strip().lower() == "auto") else language.strip().lower()
        print(f"[STT] Whisper '{model_name}' ready ({device})")

    def close(self):
        self._model = None

    def transcribe(self, audio: np.ndarray) -> str:
        """Transcribe a float32 mono 16 kHz numpy array. Returns transcript string."""
        try:
            segments, _ = self._model.transcribe(
                audio,
                language=self._language,
                beam_size=1,                       # greedy — 2-3x faster
                best_of=1,
                condition_on_previous_text=False,  # no hallucinations, faster
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 300},
            )
            return " ".join(s.text for s in segments).strip()
        except Exception as e:
            print(f"[STT] Transcription error: {e}")
            raise


class VoskSTT:
    """Streaming transcription using Vosk."""

    def __init__(self, model_path: str | None = None, language: str = "en-us"):
        from vosk import Model, KaldiRecognizer
        from core.paths import MODELS_DIR

        print("[STT] Loading Vosk model…")
        if model_path:
            model = Model(model_path)
        else:
            # Check if models exist in MODELS_DIR
            candidate = MODELS_DIR / "vosk-model-small-en-us-0.15"
            if candidate.exists() and ((candidate / "am").exists() or (candidate / "conf").exists()):
                model = Model(str(candidate))
            else:
                lang = language.strip().lower() if language and language.strip().lower() != "auto" else "en-us"
                model = Model(lang=lang)
        self._rec = KaldiRecognizer(model, 16000)
        print("[STT] Vosk ready.")

    def close(self):
        self._rec = None

    def reset(self):
        if self._rec is not None:
            self._rec.Reset()

    def process_chunk(self, audio_bytes: bytes) -> tuple[str, bool]:
        """Feed raw int16 LE PCM bytes. Returns (text, is_final)."""
        if self._rec.AcceptWaveform(audio_bytes):
            result = json.loads(self._rec.Result())
            return result.get("text", ""), True
        partial = json.loads(self._rec.PartialResult())
        return partial.get("partial", ""), False


class SpeechRecognizerBackend:
    """Unified speech recognizer backend with offline support."""

    def __init__(self, engine: str | None = None):
        if not engine:
            try:
                from memory.config_manager import get_offline_stt_backend
                engine = get_offline_stt_backend()
            except Exception:
                engine = "whisper"
        self.engine_name = engine
        self._stt = None
        self._init_engine()

    def _init_engine(self):
        try:
            if self.engine_name == "vosk":
                self._stt = VoskSTT()
            else:
                self._stt = WhisperSTT(model_name="tiny")
        except Exception as e:
            print(f"[STT] Engine init fallback/failed: {e}")
            self._stt = None

    def transcribe(self, audio: np.ndarray) -> str:
        if self._stt and hasattr(self._stt, "transcribe"):
            return self._stt.transcribe(audio)
        return ""

