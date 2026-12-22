"""Opt-in local hardware/provider checks; saves only metrics and fixed test text.

--download-model downloads the official small English Vosk model into build/.
--cloud sends only a fixed 'Say ready' request using the saved key. Microphone
samples are discarded locally and never sent to cloud or written to disk.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def cloud_check():
    from core.genai_provider import get_genai
    from memory.config_manager import get_gemini_key
    from core.gemini import live_model
    key = get_gemini_key()
    if not key:
        return {"status": "not_run", "reason": "No configured Gemini key"}
    client = get_genai().Client(api_key=key)
    started = time.perf_counter()
    try:
        async with client.aio.live.connect(model=live_model(), config={"response_modalities": ["AUDIO"]}) as session:
            await session.send_client_content(turns={"role": "user", "parts": [{"text": "Say ready."}]}, turn_complete=True)
            data_bytes = 0
            async with asyncio.timeout(30):
                async for response in session.receive():
                    if response.data:
                        data_bytes += len(response.data)
        return {"status": "passed" if data_bytes else "no_audio", "audio_bytes_received": data_bytes,
                "duration_seconds": round(time.perf_counter() - started, 3)}
    except Exception as exc:
        # Provider exceptions can contain signed URLs/request metadata. Do not
        # save raw errors or configuration in a shareable engineering report.
        return {"status": "failed", "exception_type": type(exc).__name__}
    finally:
        await client.aio.aclose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--download-model", action="store_true")
    parser.add_argument("--cloud", action="store_true")
    args = parser.parse_args()
    import psutil
    import numpy as np
    import sounddevice as sd
    proc = psutil.Process()
    report = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "python": sys.version.split()[0],
              "physical_ram_mib": round(psutil.virtual_memory().total/2**20, 2),
              "physical_4gb_test": False, "microphone_samples_saved_or_uploaded": False}
    folder = ROOT / "build" / "voice-verification"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        levels = []
        def callback(indata, frames, timing, status):
            values = np.frombuffer(indata, dtype=np.int16).astype(np.float32)
            levels.append(float(np.sqrt(np.mean(values * values))))
        with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", blocksize=1024, callback=callback):
            time.sleep(1)
        with sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16") as stream:
            stream.write(bytes(4800))
        report["audio_devices"] = {"status": "passed", "input_callbacks": len(levels), "silent_output_frames": 2400}
    except Exception as exc:
        report["audio_devices"] = {"status": "failed", "exception_type": type(exc).__name__}
    try:
        import win32com.client
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        stream = win32com.client.Dispatch("SAPI.SpFileStream")
        audio = folder / "fixed-test-phrase.wav"
        stream.Format.Type = 22
        stream.Open(str(audio), 3)
        voice.AudioOutputStream = stream
        phrase = "open notepad what time is it"
        voice.Speak(phrase)
        stream.Close()
        report["sapi_synthesis"] = {"status": "passed", "wav_bytes": audio.stat().st_size, "phrase": phrase}
    except Exception as exc:
        report["sapi_synthesis"] = {"status": "failed", "exception_type": type(exc).__name__}
    model = folder / "vosk-model-small-en-us-0.15"
    if args.download_model and not (model / "am" / "final.mdl").is_file():
        import urllib.request
        import zipfile
        archive = folder / "vosk-small-en.zip"
        urllib.request.urlretrieve("https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip", archive)
        with zipfile.ZipFile(archive) as zipped:
            # Fixed provider archive, but still constrain extraction to our folder.
            for item in zipped.infolist():
                target = (folder / item.filename).resolve()
                if not target.is_relative_to(folder.resolve()):
                    raise ValueError("Model archive contains unsafe paths")
            zipped.extractall(folder)
    if model.is_dir() and report.get("sapi_synthesis", {}).get("status") == "passed":
        try:
            from core.stt import VoskSTT
            before = proc.memory_info().rss / 2**20
            started = time.perf_counter()
            recognizer = VoskSTT(str(model))
            load_seconds = time.perf_counter() - started
            loaded = proc.memory_info().rss / 2**20
            with wave.open(str(audio), "rb") as wav:
                pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
                rate = wav.getframerate()
            if rate != 16000:
                pcm = np.interp(np.arange(0, len(pcm), rate/16000), np.arange(len(pcm)), pcm).astype("<i2")
            text = []
            started = time.perf_counter()
            payload = pcm.tobytes() + bytes(32000)
            for index in range(0, len(payload), 2048):
                result, final = recognizer.process_chunk(payload[index:index+2048])
                if final and result:
                    text.append(result)
            recognized = " ".join(text)
            report["vosk_fixed_phrase"] = {"status": "passed" if recognized == phrase else "transcript_differs",
                "transcript": recognized, "expected": phrase, "load_seconds": round(load_seconds, 3),
                "recognition_seconds": round(time.perf_counter()-started, 3),
                "rss_before_mib": round(before, 3), "rss_loaded_mib": round(loaded, 3)}
            recognizer.close()
            del recognizer
            report["vosk_fixed_phrase"]["rss_after_release_mib"] = round(proc.memory_info().rss / 2**20, 3)
        except Exception as exc:
            report["vosk_fixed_phrase"] = {"status": "failed", "exception_type": type(exc).__name__}
    else:
        report["vosk_fixed_phrase"] = {"status": "not_run", "reason": "Model or synthesized fixture unavailable"}
    if args.cloud:
        report["gemini_live"] = asyncio.run(cloud_check())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
