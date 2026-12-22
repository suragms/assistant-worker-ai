"""Check frozen onedir bundles without starting voice/network sessions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]


def check(name, folder, exe_name, voice_providers=False):
    output = ROOT / "reports" / f"lightweight-{name}-packaged-smoke.json"
    output.unlink(missing_ok=True)
    args = [str(folder / exe_name), "--runtime-smoke-test", "--report", str(output)]
    if voice_providers:
        args.append("--voice-providers")
    started = time.perf_counter()
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    process = subprocess.run(args, cwd=ROOT, timeout=60, startupinfo=startup,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    report = {"exit_code": process.returncode, "duration_seconds": round(time.perf_counter()-started, 3)}
    if output.is_file():
        try:
            report["smoke"] = json.loads(output.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            report["smoke"] = {"status": "failed", "diagnostic_file": str(output.relative_to(ROOT))}
    files = [p for p in folder.rglob("*") if p.is_file()]
    report["files"] = len(files)
    report["exe_sha256"] = hashlib.sha256((folder / exe_name).read_bytes()).hexdigest()
    report["directory_mib"] = round(sum(p.stat().st_size for p in files) / 2**20, 3)
    report["credentials_bundled"] = any(p.name == "api_keys.json" for p in files)
    report["excluded_heavy_paths_found"] = [str(p.relative_to(folder)) for p in files
        if any(part.lower() in {"cv2", "playwright", "torch", "onnxruntime", "faster_whisper"} for part in p.parts)] if voice_providers else None
    return report


if __name__ == "__main__":
    report = {
        "lightweight": check("lightweight", ROOT / "dist" / "AssistantWorker-lightweight", "AssistantWorker-lightweight.exe", True),
        "full": check("full", ROOT / "build" / "full-validation-dist" / "AssistantWorker", "AssistantWorker.exe"),
        "source_date_epoch": os.environ.get("SOURCE_DATE_EPOCH"),
        "python_hash_seed": os.environ.get("PYTHONHASHSEED"),
        "note": "Different Python/dependency environments; directory size is observed, not a controlled packaging ratio. Smoke starts no real voice session."
    }
    (ROOT / "reports" / "lightweight-package-verification.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    for name in ("lightweight", "full"):
        row = report[name]
        smoke = row.get("smoke", {})
        if (row["exit_code"] or row["credentials_bundled"]
                or not all(smoke.get(key) for key in ("ui", "desktop_agent", "runtime_constructed"))
                or smoke.get("screen") != "off" or row.get("excluded_heavy_paths_found")):
            raise SystemExit(1)
    if not all(report["lightweight"]["smoke"].get(key) for key in ("vosk_native_library", "sapi_provider")):
        raise SystemExit(1)
