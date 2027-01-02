# Phase 12 report: JARVIS 2.0 beta

Version 2.0.0-beta.1, branch `feature/phase12-jarvis2-beta-release` (contains Phase 11).

**Readiness: not ready to publish.** The code passes its checks on Linux. No Windows installer has
been built from this branch, and no person has used it.

## Audit and feature status
[PHASE12_AUDIT.md](PHASE12_AUDIT.md).

## Product identity and interface
Name JARVIS 2.0, an original icon (`scripts/make_icon.py`), version on the About page. The data
folder, `AssistantWorker.exe`, installer file name and installer identity are unchanged so that
upgrades keep data. A new install goes to `Programs\JARVIS 2.0`; an upgrade stays in the old folder.

The screens asked for map to what exists: home and conversation and voice are the main window;
Team (agent command), Activity (tasks), Intelligence, Code, Research, Documents (knowledge), Memory,
Workflows (automation), Services (integrations), System and Health, Settings, Privacy, About are
Workspace pages. Themes, keyboard navigation and empty states were already there. Screen-reader use
was not tested.

## Onboarding and providers
A nine-step guide: this PC, provider and key, voice, screen, folder, privacy, health check. Every step
can be skipped. It explains how to allow the microphone; it does not test the permission. Provider
selection, key storage, connection test, fallback and usage limits existed already.

## Task centre and workflows
Retry, save report and history added to pause, resume and cancel. Fourteen workflow templates added.

## Updates, backup, privacy
- Updates: only on a button press; installer checked against the release's `SHA256SUMS.txt`, which
  shows it arrived unchanged, not who built it (unsigned). No release is published yet, so there is
  nothing to find. Recovery from a failed install is the installer's own, plus the data backup.
- Backups: encrypted, read back after writing, settings without keys, preview, confirm, a backup of
  the current data before restoring, optional daily or weekly (last seven kept).
- Privacy page: what is on and kept, permission history, conversation notes switch. No telemetry.

## Measurements (Linux container, offscreen; not Windows)
| Measure | Value |
|---|---|
| Self-check, process start to exit | 1.16 s (three runs) |
| Peak memory during self-check | 110 MB |
| Workspace window opens | 80 ms |
| Slowest workspace page | 27 ms |
| Idle CPU, workspace open | 0.2 % |

Not measured: voice and AI latency (no microphone or provider), full-app idle use with voice on,
startup of the packaged program.

## Security
Ruff passes, mypy passes on 121 files, Bandit reports nothing at medium or above. New network access:
the update check and download (GitHub only). A backup never takes settings whose names look like
secrets, and a restore cannot bring one in.

## Tests
Run on Linux in four parts: 1529 passed, 21 skipped, 1 failed. The failure,
`test_offline_intent_routing_and_confirmation_gate`, happens on Linux only. Skipped tests need Windows
(desktop control, DPAPI); CI runs them there. Evaluations: intent 33/36, memory ranking 19/22,
seeded faults 12/14, search 12/14, unchanged from Phase 11.

## Build artefacts
None from this branch yet.

## Known limitations
[KNOWN_ISSUES.md](KNOWN_ISSUES.md).
