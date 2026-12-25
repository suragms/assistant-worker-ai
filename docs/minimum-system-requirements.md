# Minimum system requirements and validation status

Updated 15 October 2026. **4 GB compatibility is an engineering target, not a
certification.** The available test machine has 15,952.55 MiB physical RAM;
no physical 4 GB machine or memory-constrained VM was available for this pass.

| Profile | Intended hardware | Runtime behavior |
|---|---|---|
| ECO | 4 GB RAM, compatible dual-core x64 CPU, integrated graphics, SSD strongly recommended | 10 idle / 30 active visual FPS, one expensive tool at a time, 40 recent turns, 6 s shared-screen observation interval, no model/browser prewarming, optional background prompts paused |
| BALANCED | 8 GB RAM, modern multicore CPU | 20 / 60 FPS, two expensive tools, 120 turns, 2 s observation interval |
| PERFORMANCE | 16 GB or more, modern multicore CPU | 30 / 60 FPS, four expensive tools, 240 turns, 1 s observation interval |

Windows 11 x64 is the verified platform. Windows 10 is a secondary compatibility
target where the selected Python, Qt and native libraries support the installed
Windows revision; it was not tested here. ARM64 and 32-bit Windows are unverified.
The Windows wheel and provider availability must be checked before changing pins.
See [Qt's supported platforms](https://doc.qt.io/qt-6.11/supported-platforms.html)
and [Vosk's installation guidance](https://alphacephei.com/vosk/install).

Hardware classification uses OS-reported total physical memory, with a 4.5 GiB
ECO boundary to accommodate memory reservations and a 14 GiB PERFORMANCE boundary
for nominal 16 GB systems. Two or fewer logical processors also select ECO.
AUTO selects a stable tier at process start. Temporary free-memory fluctuations
never upgrade a 4 GB system to a larger hardware tier. Explicit preferences are
retained but capped by hardware capability. Battery operation or sustained high
system CPU temporarily applies ECO, then recovers after the condition clears.
Memory pressure has separate entry/exit thresholds scaled to total RAM.

At startup, ECO hardware or a saved ECO preference limits native numerical
worker pools to one thread when no explicit user environment override exists.
This preserves CPU capacity for microphone and UI work and reduces Windows
committed stack memory. Native pool changes require restart; visual/observation
and expensive-task limits still change live. Existing native-thread environment
settings are respected.

Use **Settings → Screen, privacy & appearance → Performance profile** to choose
AUTO/ECO/BALANCED/PERFORMANCE. The conversation shows the effective profile and
pressure. Microphone controls, confirmations, sharing scope, ongoing safe actions
and active voice sessions remain available during degradation. Reduced motion,
minimize/tray suppression, and the floating controller remain supported.

## Lightweight installation

Use a clean Python 3.11 x64 environment. Python 3.14.4 was also tested from
source; untested intermediate/newer versions are not automatically certified.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-lightweight.txt
.\.venv\Scripts\python main.py
```

Gemini Live requires the existing configured API key and a working internet
connection. Offline Vosk/SAPI voice requires no cloud request. Download **Vosk
English Small** explicitly in Settings → Offline voice and models, and select Vosk as the
offline STT backend. The English model is not a multilingual accuracy guarantee.
Existing saved Whisper preferences are preserved. Whisper needs its separate
`faster-whisper` package and downloaded model; Kokoro and wake word remain opt-in.
New installations choose Vosk when Whisper is absent or the hardware tier is ECO.

`requirements-core.txt` contains UI/audio/system/Windows controls;
`requirements-cloud.txt` supplies Gemini; `requirements-offline.txt` supplies
Vosk/SAPI; `requirements-automation.txt` adds Playwright/legacy desktop extras;
`requirements-optional.txt` adds dashboard, camera/video, documents and community
integrations. `requirements.txt` remains the convenient full install. Browser
binaries and speech models are separate explicit downloads.

Missing optional providers report an unavailable feature without preventing core
startup. The lightweight frozen build deliberately excludes those providers;
use the full distribution for them. Adding Python packages beside a frozen EXE
does not extend that bundle automatically.

## Distribution

```powershell
# Windows x64 / Python 3.11 runtime + build + test lock, including hashes:
python -m pip install --require-hashes -r requirements-lock-windows-py311.txt
python -m PyInstaller --noconfirm --clean AssistantWorker-lightweight.spec
.\dist\AssistantWorker-lightweight\AssistantWorker-lightweight.exe --runtime-smoke-test --voice-providers --report build\lightweight-smoke.json
```

Distribute the complete onedir folder, including `_internal`. Models remain in
the existing per-user models directory. The full and console-debug specs remain
available. No installer, Windows 10 deployment, 4 GB device or long-duration
production workload is certified by a smoke check. See the
[engineering report](performance-optimization-report.md) for measured scope.

The full-install counterpart is `requirements-lock-full-windows-py311.txt`.
Both locks pin transitive versions and hashes; use the same Windows/Python
toolchain and assets for repeatable builds. Set `SOURCE_DATE_EPOCH` to a stable
source revision timestamp before building to avoid a variable executable build
timestamp (the pinned PyInstaller version honors it). Input collection in the
specifications is sorted. The full validation bundle in this pass used the
existing Python 3.14 environment; the new full Python 3.11 lock was resolved,
not claimed as an independently installed/tested full-provider environment.
