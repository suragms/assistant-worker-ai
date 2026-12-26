# Phase 5 audit: production readiness

Branch `feature/phase5-production-readiness`, from `main` at `674ce0a` (Phase 4 merged, PR #6).

## Baseline

| Check | Result |
|---|---|
| Tests, Linux | 1239 passed, 19 skipped, 1 failed (Windows-only test) |
| Tests, Windows CI (same code) | 1257 passed, 2 skipped; installer built, installed, started |
| Ruff (errors, pyflakes, bugbear) | 236 findings, mostly unused imports; 1 undefined name |
| Mypy | 300 errors in 68 files; never part of CI |
| Bandit (medium and up) | 3 high, 6 medium (below) |
| pip-audit on the shipped lock files | 9 vulnerable packages in the full lock, 4 in the small one |
| Secrets in the tree or history | none found |
| Startup self-check, Linux, offscreen | 1.2 to 1.3 s; importing `main` 0.36 s |

## Priority 1: release blockers

| # | Finding | Fix |
|---|---|---|
| 1 | The installer ships packages with published vulnerabilities: Pillow 12.3.0 (43 advisories), pyasn1, cryptography, certifi, soupsieve, oauthlib, setuptools, opentelemetry-api, and the abandoned PyPDF2 | Upgrade and re-lock; replace PyPDF2 with pypdf; audit in CI |
| 2 | No connector, AI provider or microphone path has been tried live in CI or by the developer | Needs the owner's accounts and PC; a written checklist |
| 3 | The installer and executable are not code-signed | Needs a certificate; document and publish checksums |

## Priority 2: fix in this phase

| # | Finding |
|---|---|
| 4 | The installer's desktop shortcut goes to the all-users desktop (`{commondesktop}`) in a per-user install, which fails without administrator rights |
| 5 | An upgrade leaves files of the older version inside the program folder |
| 6 | The version is written by hand in two places and the app itself has none; no tag, release or checksum |
| 7 | An error on a background thread, or a native crash, leaves nothing in the log |
| 8 | Closing the app stops the voice session but does not stop or wait for running background work |
| 9 | No health report and no way to export diagnostics |
| 10 | CI has no lint, type check, security scan, dependency audit or release artifact |

## Priority 3

| # | Finding |
|---|---|
| 11 | Bandit: `mktemp` in video transcription (race); MD5 used for a non-security id |
| 12 | `main.py` and `ui.py` are over 3,000 lines each; splitting them is a large change with little behaviour coverage |
| 13 | 137 `try/except/pass` blocks |
| 14 | Leftover one-off scripts in the root: `patch_llm.py`, `configure_json.py` (nothing uses them) |

Checked and not a problem: the `tarfile.extractall` findings (members are validated first), the
dashboard listening on all interfaces (that is phone control; TLS, off until started), the two
`shell=True` calls (fixed command strings), and memory retrieval (about 1 ms for 200 notes).

## Data

There is no database. State is JSON written atomically through `core/safe_store`, which keeps a
damaged file aside. No migration is pending.

## Performance

Measured paths are fast; no bottleneck worth optimising was found offline. Voice response time and
model latency depend on the provider and microphone and cannot be measured here.

## What cannot be verified here

A clean physical Windows PC, live services, microphone and speakers, screen readers, and signing.
