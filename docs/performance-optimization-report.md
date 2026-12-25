# Assistant Worker lightweight engineering report

15 October 2026. This change extends the existing application. It preserves its
voice/UI facades, stored preferences, user data, Gemini routing, plugin contracts,
confirmation gate and desktop verification boundary. No remote, release or user
application was modified to reclaim resources. Existing uncommitted Phase 3
desktop-agent changes were present before this work and were left in place.

## Audit and evidence

The audit covered the complete source inventory: entry point, configuration and
memory modules, UI facade and widget modules, resource governor, offline fallback,
STT/TTS, device probing and echo processing, action/plugin discovery, screen
context/capture/observer and Windows UIA paths, browser session ownership,
dashboard, both original specs, dependencies, all test modules, benchmark scripts,
and the existing architecture/performance reports. Generated build/dist trees
were treated as outputs; credentials and user conversations were not printed.

Confirmed problems in the pre-change execution paths:

* `main` imported `actions.screen_processor`, loading OpenCV before a camera
  request; action discovery imported Playwright and all other action modules.
* `ui` imported Qt multimedia and started `_SysMetrics` even though metric bars
  were disabled. The mic meter polled every 33 ms despite signal-driven updates.
* `OfflineFallbackManager` tried to initialize local speech on construction;
  wake readiness imported an optional model package just to locate its files.
* Hardware selection used available RAM without a physical-memory tier. CPU and
  battery query helpers did not affect policy. GUI policy reads sampled the OS.
* Speaker input was unbounded. Callback queue overflow could become an unhandled
  event-loop callback error. Conversation session history grew until disconnect.
* The dashboard started automatically. Optional background prompts ignored the
  governor. Its command queue was unbounded.
* Browser close stopped its provider/context but left its event loop running;
  failed initialization did not promptly signal the waiting caller.
* Resource listeners captured voice widgets strongly and were never removed.
  Activity listener removal also recreated a Qt bound-signal wrapper instead of
  removing the exact registered callable; a new minimize/destruction test caught
  this additional leak and teardown fault.
  Screen caches could retain full screenshots. Connectivity probes did not close
  their socket objects deterministically.
* Offline Only mode did not start a local microphone/STT loop. Python 3.11 import
  exposed an undefined `Any` annotation hidden by Python 3.14's lazy annotations.
* Earlier Phase 2 benchmarks used `time.sleep` without continuously running Qt's
  event loop. Several labels represented imports or UI simulations rather than
  actual cloud/STT sessions. The older system-memory report did not measure
  process RSS. Those numbers cannot certify the acceptance targets.

Suspected or unverified concerns are kept separate: broad third-party plugins
can allocate their own threads/caches; native providers can retain allocator
arenas after release; compositor/GPU costs and acoustic accuracy need device
tests; large model-download/disk scans may have device-specific latency. No
universal Windows thermal-pressure signal was established. It is reported as
unavailable rather than inferred from an unreliable ACPI temperature.

## Implemented stages and files

| Area | Files | Result |
|---|---|---|
| Hardware/pressure | `core/resource_governor.py` | Stable AUTO tier, separate free-memory hysteresis, CPU debounce/recovery, battery override, RSS/private commit metrics, one stoppable sampler; existing mode/pressure/policy interfaces retained |
| Native startup budgets | `core/runtime_environment.py`, `main.py`, `ui.py` | ECO native CPU pools configured before NumPy/model import; explicit environment overrides preserved, no permanent native downgrade from transient pressure |
| Startup and dispatch | `core/lazy_tools.py`, action/plugin loaders, `main.py`, wake readiness, UI | Literal metadata discovery without executing providers, deferred optional imports, validation again on first use; dynamic declarations retain legacy loading on the startup worker |
| Voice | `core/offline_voice.py`, offline fallback, STT/TTS, echo, audio devices, config | One selected local recognizer, bounded queues, owned microphone, SAPI on its worker, local-only model loading, explicit release, CPU thread limits, lazy Kokoro and cancellable producer backpressure, bounded FFT-layout cache |
| Runtime lifecycle | `main.py`, browser controller, dashboard, Windows event hooks | Bounded playback/microphone/command queues, adaptive tool admission reserving audio workers, bounded executor, cancellable run loop, client close, browser thread join, closed probe sockets, opt-in Remote Control |
| UI and privacy | `ui.py`, voice orb, agent controls, screen context/observer/Windows provider | Worker-to-Qt policy signals, weak/detached listeners, compact history, owned observer pool, nonblocking device picker, no idle meter polling, adaptive observation/capture, screenshot-free caches |
| Distribution | three specs, dependency groups, Windows Python 3.11 hash lock, setup | Optional lightweight onedir alongside full/debug builds; explicit Vosk DLL collection, native DLL/path isolation retained; unused integrations and SDK test packages excluded |
| Evidence | new benchmark/voice/browser scripts, regression tests, README and requirements document | Repeatable actual measurements and explicit simulation/coverage labels |

Privacy scope and in-flight generation checks remain authoritative. Requested
screen observations stay on demand unless sharing is explicitly enabled. A
critical resource transition reduces optional work; it does not close unrelated
applications, kill a live voice session, replay an action, approve a request or
delete persistent conversation data. Idle local recognizers are released on mode
transition. Active safe operations are allowed to finish. No periodic forced
garbage collection was introduced.

## Measurement method

`scripts/benchmark_lightweight.py` records fresh-process import/constructor time,
RSS, Windows private commit, process CPU seconds/wall seconds, threads, handles,
child processes and active descendant Qt timers. Qt runs throughout each sample.
One-core CPU is reported (one fully used core = 100%); this is not Task Manager's
whole-machine normalization. Private commit is **not** private working set.

`reports/lightweight-before.json` and its three run files were captured before
optimization. After files use the same source UI/runtime-constructor workload.
Listening/speaking labels are visual simulations: no microphone, cloud session
or browser starts in that benchmark. The live provider checks are separate.
Runs occurred on a shared Windows 11 host with fluctuating system load; short
CPU/startup samples are observational, not a controlled causal speedup claim.

Measured tables and final package/test evidence are recorded below. All sizes
are MiB (2^20 bytes), even where the original brief used MB.

## Acceptance boundaries and remaining validation

The 250 MiB idle, 400 MiB cloud voice, 700 MiB Vosk voice and <2% idle CPU values
remain engineering targets. A passing source-constructor sample or fixed-phrase
provider test does not certify a full voice session, real-world recognition
accuracy, latency under contention or absence of long-run memory growth.

The tested physical host has approximately 16 GB RAM. Hardware/pressure/battery
tests inject policy inputs; they neither restrict physical memory nor emulate
an integrated GPU reservation. Physical 4 GB Windows and Windows 10 acceptance
remain open. Foreground restrictions can skip the isolated desktop fixture.
No conclusion about thermal throttling is available. Optional Whisper/Kokoro and
wake-model inference were not exercised with real models in this pass.

The full source install retains existing integrations. The current legacy UI
already lacks an embedded video-player instance; the existing unavailable
response/browser fallback is preserved, without claiming embedded playback was
tested. Dynamic plugin metadata may still require import at discovery to retain
API compatibility. Third-party plugin resource use is not governed internally.
Remote Control starts on explicit request; its first click schedules startup and
the conversation asks the user to reopen it when ready. LAN/firewall/phone flows
were not activated during verification.

Before advertising 4 GB support: run the supplied scripts on a physical 4 GB
dual-core SSD machine, exercise real accents/noise and continuous cloud/offline
voice, perform an hour-scale repeated-session soak with handle/thread/RSS trends,
verify battery transitions and tray interaction, and test the delivered bundle
on clean Windows 10/11 installations. These are acceptance tasks, not claimed
completed results.

The Windows Python 3.11 hash lock was compared against the installed isolated
environment: no version mismatches (`reports/lightweight-lock-verification.json`).
Full dependency resolution also completed for Python 3.11 and 3.14. Native Vosk
DLLs were initially missing from a frozen provider check; the specs now collect
them explicitly. Source tests exposed and fixed a queued-playback race in which
Stop could otherwise allow a blocked old audio chunk back into the queue.

An initial model-soak helper retained completed Future objects through recursive
single-shot callback closures. Its extra handles were a measurement-helper defect:
the helper now uses an owned polling timer that disconnects and deletes itself.
The corrected UI/model cycle results and separate native-provider isolation are
reported below; native post-release memory retention is still disclosed.

An application-runtime fixture now exercises real Gemini transport and its normal
configuration/receive/playback tasks plus actual local Vosk recognition/replies.
Audio input/output is explicitly synthetic; personal prompt/memory and tools are
removed from the fixed cloud request. Closed fixture streams drop callback owner
references. Runtime offline callbacks use weak ownership, plugin notices capture
the UI rather than the runtime, and completed run tasks/loops are detached to
avoid waiting for cyclic garbage collection to release old runtime objects.
Settings persistence is checked by applying the actual dialog to an isolated
settings file and recreating the window. Tray close/restore is exercised through
the application's activation handler.

First-launch setup now offers the existing offline voice mode without requiring
a cloud key. Setup recovery merges settings using an atomic file replacement;
invalid settings are reported and left intact. Completed setup overlays release
their key field. Tests use isolated files and do not change personal settings.
Model download workers have independent ownership, bounded concurrency and
cooperative cancellation. Closing their overlay cannot destroy a running thread;
completed workers are deleted. On process exit, cancellation waits for a running
network operation to return or time out, so exit can be delayed by that timeout.
Stop invalidates queued tool requests and old offline recognition generations,
including requests that were waiting when a later command resumes automation.

## Required-test coverage

| Requested check | Evidence and scope |
|---|---|
| Startup, shutdown, repeated lifecycle | Fresh-process benchmarks, both frozen runtime checks, cancellation tests, repeated actual voice-loop fixtures |
| Minimize/restore and tray | Real Qt state benchmark, floating-controller destruction test and application's tray activation handler; no manual tray-icon click certification |
| Cloud connection | Actual Gemini fixed requests and application transport fixture; one later no-audio timeout is retained below |
| Offline mode and speech input | Actual Vosk fixed synthesized phrase through provider and runtime; generation cancellation test; no natural accent/noise accuracy study |
| Speech output | Actual Windows SAPI synthesis and hardware output opening; application fixture uses paced silent playback |
| Screen off/on | Privacy/generation/cache and scope tests; frozen checks start with screen off; no claim of a complete live sharing session |
| Desktop automation | Existing safety/verification tests and Windows UIA fixture; foreground-dependent real click was skipped by Windows restrictions |
| Browser initialization | Actual local headless Chromium startup, literal fill, verified click, password refusal, teardown; mocked failure/restart paths |
| Settings persistence | Real dialog save/recreate against isolated settings, keyless setup, invalid-config protection |
| Model load/unload | Ten UI/Vosk cycles and thirty standalone native cycles; model-download cancellation/deletion regression tests |
| Low memory and battery | Injected hardware/pressure/power snapshots, hysteresis and recovery tests; physical transitions remain untested |
| Network disconnection | Mocked session failure/fallback/cancellation; actual provider connectivity checks; no physical network-adapter disconnect |
| Packaging | Full and lightweight onedir builds and native/runtime smoke checks; debug spec compiled only |

## Build reproducibility

Install into a clean Windows Python 3.11 environment using the appropriate
`requirements-lock-*-windows-py311.txt` with `--require-hashes`. The full lock is
resolved; only the lightweight lock was installed and compared in Python 3.11.
Asset/provider collections are sorted. Final builds set `PYTHONHASHSEED=0` and
`SOURCE_DATE_EPOCH` to the source commit timestamp before invoking PyInstaller.
Keep the same Python/Windows/toolchain and source tree, including uncommitted
changes, to repeat a build. No claim of byte-identical outputs across machines
or independent rebuilds is made.

## Memory storage

Memory stays one JSON file, without a database or a vector index. Median of 30 runs (10 for a save),
Linux container with 4 cores, Python 3.13; not measured on Windows or on a low-end PC.

| Facts stored | File | Recall | Prompt block | Saving one fact |
| --- | --- | --- | --- | --- |
| 100 | 10 KB | 0.6 ms | 0.6 ms | 1.2 ms |
| 500 | 55 KB | 3.0 ms | 3.2 ms | 2.1 ms |
| 2000 | 222 KB | 12.6 ms | 13.8 ms | 9.0 ms |

About 200,000 characters is the point where the oldest entries start to be dropped, so 2000 is near the
most it holds. Recall matches words and a short list of related words. It is not semantic search.

## Phase 2 measurements

Taken to see what the reliability and safety work costs, not to claim a speed-up: nothing in Phase 2
was optimised for speed, and ECO, BALANCED and PERFORMANCE are unchanged. Linux container with 4
cores, Python 3.13, Qt offscreen; **not measured on Windows or on a low-end PC**.

| What | Before (`main`, `66ee9b8`) | Phase 2 |
| --- | --- | --- |
| Importing the app, median of 7 fresh processes | 0.224 s | 0.233 s |
| Building the window and runtime, same runs | 0.206 s | 0.220 s |
| Resident memory afterwards | 102.6 MiB | 103.0 MiB |

The differences are within the variation between runs.

| Added cost, median | Time |
| --- | --- |
| Gate, a tool that only reads or changes a setting (2000 calls) | 1.5 to 2.6 µs |
| Gate, creating a file, which looks at the disk first (2000 calls) | 0.18 ms (99th percentile 0.39 ms) |
| Task record, one checked plan step with 30 tasks stored (200 runs, 22 KB file) | 0.37 ms without, 6.73 ms with |

A question on screen waits for the person, so its cost was not measured. The screen and the tool were
stand-ins in all three rows. Memory recall is measured above.

<!-- measured-results -->
## Measured results (generated from saved evidence)

Three fresh source processes per side, Python 3.14.4, Windows 11, 15,952.55 MiB physical RAM. Each state is a short three-second sample.

| UI state | Before RSS MiB | After RSS MiB | Before one-core CPU % | After one-core CPU % |
|---|---:|---:|---:|---:|
| visible idle | 187.73 | 156.88 | 1.56 | 3.14 |
| listening ui simulation | 188.60 | 156.27 | 3.12 | 9.40 |
| speaking ui simulation | 188.70 | 157.12 | 1.56 | 11.49 |
| minimized | 189.36 | 157.16 | 0.52 | 0.00 |
| tray hidden | 189.38 | 156.99 | 1.56 | 0.52 |
| restored idle | 189.40 | 157.04 | 2.09 | 3.62 |

Median import time: 1.029 → 0.384 s; constructor time: 1.815 → 0.642 s.

These timings are warm-filesystem observations on a shared machine. Automatic policy and ambient load can differ between runs; CPU improvements are not assumed from smaller RSS.

After-run effective profiles: ['PERFORMANCE']. Baseline effective profiles were not saved in its JSON. Higher active UI CPU at a higher automatic animation rate is reported without claiming an improvement; microphone/STT processing is absent from these states.

Separate explicit ECO-mode check on the same physical 16 GB host: idle RSS 155.64 MiB, one-core idle CPU 0.78%. This overrides the software profile only and is not a physical or constrained 4 GB test.

Before: visible idle median private commit 334.19 MiB, 22 threads, 1260 handles; hidden descendant Qt timers 1. Eager optional modules: ['cv2', 'playwright.async_api', 'PyQt6.QtMultimediaWidgets'].

After: visible idle median private commit 308.67 MiB, 22 threads, 1128 handles; hidden descendant Qt timers 0. Child process counts were [0]. No optional heavy startup modules were loaded after the change: [].

### Verification actually run

| Check | Result |
|---|---|
| Python 3.11.15 suite | 135 passed, 2 skipped, 0 failures, 0 errors |
| Python 3.14.4 suite | 135 passed, 2 skipped, 0 failures, 0 errors |
| Interactive Windows UIA | 1 passed, 1 skipped, 0 failures, 0 errors |
| audio_devices | passed |
| sapi_synthesis | passed |
| vosk_fixed_phrase | passed |
| gemini_live | passed |
| Local headless Chromium fixture | passed; literal fill, verified click, password refusal |
| Paint/resize/state stress script | Completed with no reported painting errors |

The standalone Vosk/SAPI fixture recognized the fixed synthesized phrase exactly. Model load 0.802 s; recognition 0.699 s; RSS 77.37 → 201.53 → 88.42 MiB after release. This excludes the application UI and is not a natural-speech accuracy benchmark.

Gemini Live returned 31682 audio bytes in the fixed-request check (2.695 s total connection/request duration). Microphone data was neither saved nor uploaded. This was a provider connection check, not a full microphone-to-cloud app-session RSS/latency test.

UI + Vosk actual load/release exercise (Python 3.11): 10 cycles; loaded RSS 274.89–276.61 MiB; first/last after-release RSS 159.02/160.82 MiB. First/last native threads 23/23; handles 1210/1209. No live speech was captured during these cycles. Short bounded exercises do not establish hour-scale leak freedom.

### Application voice-loop fixture

The real application UI, Gemini configuration/transport/receive/playback tasks and local recognition/reply routing were exercised. Audio I/O uses fixed synthetic input and a paced silent output sink. Personal prompt/memory and tools are removed from the fixed cloud test request. Separate real hardware/provider checks above cover device opening and speech synthesis. These samples are not a physical 4 GB or natural-speech test.

| Mode | Sessions completed | Peak observed RSS MiB | Active private commit MiB range | End threads | All fixture streams closed |
|---|---:|---:|---:|---|---|
| cloud | 1/2 | 196.39 | 113.61–116.02 | [18] | True |
| offline | 5/5 | 337.09 | 1289.89–1293.93 | [17, 18] | True |

Native-thread environment in this fixture: `{'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}`. Child process counts after loop shutdown: [0]. Full details, including per-cycle handles, are in `reports/lightweight-runtime-voice.json`.

Windows private commit was substantially higher than resident memory during Vosk decoding and remained partly retained afterward. This matters for pagefile/commit capacity and prevents treating a small RSS sample as proof of 4 GB smoothness or unlimited-session leak freedom.

This run includes 1 unsuccessful session(s): cloud cycle 2: timed_out. The cloud fixture waited 45 seconds for output before stopping cleanly. A separate subsequent provider health request returned audio (`reports/lightweight-cloud-health-after-timeout.json`); the timeout's cause is unresolved. It is not counted as a pass.

Offline fixed-phrase recognition matched in 5/5 sessions. Earlier native-budget fixture evidence is also retained in `reports/lightweight-runtime-single-native-thread.json`; these short samples do not replace a long soak.

Native-budget comparison before the first cloud connection: Windows private commit 310.09 → 86.96 MiB; threads 25 → 18. This is an observed startup/native-pool comparison on the same shared host, not a universal savings guarantee.

Independent native-provider isolation: 30 actual standalone Vosk cycles. Handle counts 228–229; first/last released RSS 48.55/82.62 MiB; first/last threads 11/13. Loaded RSS stayed within 163.71–165.93 MiB. Post-release native allocator retention remains observable and is not a proven leak-free result.

Lightweight bundle: exit 0, 215.90 MiB, 275 files; runtime smoke: `{"ui": true, "desktop_agent": true, "screen": "off", "voice_started": false, "runtime_constructed": true, "vosk_native_library": true, "sapi_provider": true}`. Credential file bundled: False.

Full bundle: exit 0, 510.17 MiB, 1386 files; runtime smoke: `{"ui": true, "desktop_agent": true, "screen": "off", "voice_started": false, "runtime_constructed": true}`. Credential file bundled: False.

The lightweight bundle is Python 3.11; the full validation bundle uses the existing Python 3.14 environment. Their size difference includes environment/provider differences. Full-bundle optional voice models absent from that environment were not certified. Debug spec was inspected/compiled, not separately frozen. The full validation output is under build/full-validation-dist to preserve the existing dist/AssistantWorker output.

### Reproduce

```powershell
python scripts/benchmark_lightweight.py --output reports/new-measurement.json --seconds 3 --repeat 3
python scripts/validate_voice_windows.py --output reports/new-voice.json --download-model --cloud
python scripts/validate_browser_lightweight.py
python scripts/validate_voice_runtime.py --cloud --cycles 5 --output reports/new-runtime-voice.json
python scripts/benchmark_lightweight.py --output reports/new-vosk-ui.json --repeat 1 --seconds 2 --vosk-model build/voice-verification/vosk-model-small-en-us-0.15 --vosk-cycles 10
python scripts/validate_package_lightweight.py
python scripts/report_lightweight.py
```

The voice validation command explicitly opens local audio devices, downloads a fixed official model and makes a fixed cloud request. It does not change the selected user model or copy test models into user data. Raw evidence is under reports/lightweight-*.json and reports/lightweight-*.xml.
