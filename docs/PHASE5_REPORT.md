# Production-readiness report, 1.1.0-beta.1

## Classification: BETA READY

It is fit for testers who know it is a beta. It is **not** a release candidate: nothing has been
tried by a person on a clean PC or against a live AI provider, account or microphone, and the
installer is unsigned.

## 1. Initial audit
[The audit](PHASE5_AUDIT.md), taken before any change: 1239 tests passed, 19 skipped (Windows only),
1 failed on Linux (a Windows-only expectation); 9 packages with published vulnerabilities; no secrets
in the tree or history; installer and diagnostics gaps. No database exists, so there are no migrations.

## 2. Architecture
One version source (`core/version.py`), one diagnostics module, timing at the single tool gate.
No large refactor: `main.py` and `ui.py` remain over 3000 lines each. Type checking covers the
modules listed in `mypy.ini` (the clean ones); the others still have findings.

## 3. Performance
Same machine (Linux container), median of 7, the code before this phase against after:

| Measure | Before | After |
|---|---|---|
| Import of `main` | 0.243 s | 0.243 s |
| Offline self-check, start to exit | 1.11 s | 1.12 s |
| Tool gate overhead | 0.001 ms | 0.002 ms |
| Health report (new) | — | 88 ms, off the window's thread |

No bottleneck was found in what can be measured offline, so nothing was optimised and no speed gain
is claimed. Voice, model and browser latency need live services and were **not measured**.

## 4. Reliability
Added: background-thread and native crash records, detection of a run that did not end, shutdown
that stops jobs and waits up to 5 s for the step in hand. Already present and kept: atomic file
writes, damaged files set aside, encrypted checkpoints of unfinished plans, retries with back-off
for safe requests, and no automatic repeat of a write whose outcome is unknown.

## 5. Security
| Finding | State |
|---|---|
| Published vulnerabilities in dependencies, PyPDF2 unmaintained | Upgraded; lock files rebuilt |
| Pillow CVE-2026-137940 | **Open**: no fixed release; the affected ImageMath operation is not used |
| Environment Groq/OpenRouter key added to any address containing the host name | Fixed |
| Browser tool typed into password fields | Fixed |
| Temporary audio file name could be taken by another program | Fixed |

This was a review by the same assistant that wrote much of the code, with ruff, bandit and
pip-audit. It is not an independent audit or a penetration test.

## 6. Interface
A health page with provider check and diagnostics export; the version is in the log and report.
Themes, navigation and the other panels are as in the previous phase. **Not verified:** screen
readers, high-contrast mode, display scaling.

## 7. Windows packaging
Per-user installer with version metadata; desktop shortcut and upgrade leftovers fixed; silent
uninstall keeps user data; SHA-256 file. CI installs, upgrades, starts and uninstalls on a GitHub
Windows runner, which is not a clean consumer PC. **No code signing.**

## 8. CI/CD
Windows build and tests; lint, type check, bandit, dependency audit (also weekly); tests on Python
3.12; a tag makes a draft release. The release workflow has **not run**: it needs a tag.

## 9. Tests
Linux, this code: 1259 passed, 19 skipped (Windows only), 1 failed (the known Windows-only test).

| Where (commit `1fbb1f3`) | Result |
|---|---|
| Windows, Python 3.11 ([run](https://github.com/suragms/assistant-worker-ai/actions/runs/51950765632)) | 1277 passed, 2 skipped |
| Windows, Python 3.12 ([run](https://github.com/suragms/assistant-worker-ai/actions/runs/51950430025)) | 1277 passed, 2 skipped |
| Windows package: build, install, upgrade, start, uninstall, checksum | passed |
| Lint, type check, security scan, dependency audit | passed |

## 10. Known limitations
- The wake word is not in the installed app; no automatic updates.
- A browser must be installed for browser automation.
- Encryption of keys protects against other users, not against programs running as you.
- Prompt injection is mitigated, not solved.
- Elevated windows cannot be controlled.

## 11. Remaining before a release candidate
1. A person completes [the checklist](RELEASE.md#verification-checklist) on a clean Windows 11 PC.
2. Each AI provider and connected service is tried with a real account.
3. A decision on code signing (needs a purchased certificate).
4. A first run of the release workflow from a test tag.

## 12. Why this classification
Above development-ready: the automated tests, build, install, upgrade and uninstall checks run on
Windows. Below release candidate: the four points above, any of which could reveal a defect that
automated tests with stand-ins cannot.
