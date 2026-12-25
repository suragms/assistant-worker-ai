# Phase 2 completion report

Branch `feature/phase2-autonomous-intelligence`, started from `main` at `66ee9b8`. Not merged, and no
release was published. The existing application was extended; nothing was rewritten as a whole.

**In short:** the security findings are closed except two that were accepted, stored data survives bad
writes, plans are recorded and can be resumed, and the other areas of the brief were improved where
the audit showed gaps. Several items in the brief are only partly done or not done; they are listed
below. Nothing has been tried against a live AI model or by a person on a real Windows PC.

Related: [test report](PHASE2_TEST_REPORT.md), [security report](PHASE2_SECURITY_REPORT.md),
[architecture audit](PHASE2_ARCHITECTURE_AUDIT.md), [plan](PHASE2_IMPLEMENTATION_PLAN.md),
[architecture notes](architecture-upgrade.md), [measurements](performance-optimization-report.md).

## The brief, phase by phase

| Phase | State | Done | Not done |
|---|---|---|---|
| 0 Audit | Done | Architecture audit, security audit, plan | |
| 1 Orchestration | Partly | Task IDs, states, a verification record per step, bounded retries, no repeat of what may have happened, cancel, pause, resume, progress by voice and text, kept across restarts | Planning and intent stay with the AI model and the existing local router. No execution graph or scheduler: a plan is a list and one runs at a time. Single actions are not recorded. The example request ("open my latest report, analyse it, summarise it") was not tried with a live model |
| 2 Memory | Partly | Importance, expiry, duplicate detection, recall of related words, export, forget one or all, private values refused, old files still load | No semantic or vector search and no SQLite (measured: the JSON file is enough at its size). No memory per project folder. No new conversation summarising |
| 3 AI providers | Partly | Error kinds, retries with backoff, rate-limit waits, reply timeout, connection test, active provider shown, no silent switch, keys encrypted | Replies from OpenAI, Claude and Ollama are not streamed. No single manager class; `core/providers` is the central place. A request given up with Stop may still be billed |
| 4 Recovery | Partly | Retry policy, checkpoints, interrupted-session recovery, damaged-file recovery, one redacting log with failures and action history | No app-wide set of exception types. Tools other than `desktop_agent` have no overall time limit: a limit that only stopped waiting would let the action go on after the model was told it failed. Many messages in `core/` are still only printed, so the installed app loses them |
| 5 Security | Done, with two accepted | See the security report | A settings page for permissions; a screen for the action history |
| 6 Voice | Partly | Stop no longer swallows the next answer; a lost microphone or speaker is handled and said. Streaming, voice activity detection, device choice, reconnection and offline voice existed before | No change to recognition or detection. Interrupting speed was not measured. **Talking over the assistant does not interrupt it** (as before: the microphone is not sent while it speaks); use Stop or Esc |
| 7 Computer and browser | Partly | A check already true before the action no longer counts; late controls are waited for; approved keys return to the right window | No new work on accessibility reading, UIA errors or navigation checks beyond that |
| 8 Tests | Partly | New tests for each change; see the test report | No tests against a live model or real hardware |
| 9 Performance | Measured only | Startup, memory, the gate and the task record measured on Linux; ECO, BALANCED and PERFORMANCE unchanged | Nothing was optimised. Not measured on Windows or a low-end PC |
| 10 Documentation | Done | README, changelog, architecture notes, measurements and these three reports | |

## What changed, by module

| Area | New | Changed |
|---|---|---|
| Permission gate | `core/file_safety.py`, `core/window_focus.py`, `core/untrusted.py` | `core/legacy_policy.py`, `core/confirm.py`, `core/prompt.txt`, most of `actions/` |
| Tasks | `core/orchestration/` | `core/agent_runtime.py`, `core/action_executor.py`, `core/agent_actions.py`, `actions/desktop_agent.py` |
| Stored data and privacy | `core/safe_store.py`, `core/secret_store.py`, `memory/privacy.py`, `memory/commands.py` | `memory/memory_manager.py`, `memory/config_manager.py`, `core/app_logging.py`, `core/routines.py` |
| AI providers | `core/providers/health.py` | `core/providers/` |
| Phone | | `dashboard/server.py` |
| Voice and app shell | | `main.py` |
| Interface | | `ui.py`, `widgets/` (memory, provider settings, header, questions) |

## Dependencies and settings

- **New dependencies:** none. Requirements files, build specs and the workflow are unchanged.
- **New setting:** `ai_timeout_seconds` in `api_keys.json` (no switch on screen).
- **Stored differently:** API keys are encrypted with Windows DPAPI at the next start. Memory entries
  may carry `important` and `expires`.
- **New file:** `tasks.json` in the configuration folder.
- **Plugins:** a plugin call now asks first unless the plugin declares `"confirm": False`.

## Behaviour you may notice

- More requests ask first: typing, key presses, running code, installing packages, replacing files and
  plugin actions. Everyday requests such as volume, opening an app or searching still run at once.
- Some results now say "done, but not confirmed".
- "Build me a script" no longer fixes and reruns a failed program by itself. The developer agent still
  fixes, asking before each new run, and starts only Python and Node programs.
- Help with an error on the screen needs that window to be shared.
- An older version of the app cannot read the encrypted keys and asks for them again.

## Still to try on a real PC

1. Ask it to type into Notepad, press Allow, and see that the text lands in Notepad.
2. Press Stop while it is speaking, then ask something else: it should answer.
3. Unplug the microphone, then the speaker, during a voice session.
4. Start a task of several steps, quit halfway, start again and say "task status", then "resume task".
5. Settings → AI provider → Test connection, with your own key.
6. Control from your phone on your own Wi-Fi.
7. Press Allow while it is still working on the other parts of the same request.

## Other notes

- `core/agent_session.py`, `BrowserAgent.click_element`, `BrowserAgent.handle_download` and the
  `_get_api_key` functions in seven action modules are not called by the app; an eighth, in
  `computer_control`, serves only the blind `screen_find`, which the gate refuses. They were left in
  place.
- A game-update task created earlier while the app ran as administrator stays until it is deleted in
  Task Scheduler (`AssistantWorker_GameUpdater`).

## Installation

Unchanged: see the [README](../README.md). To try the branch before merging, check it out and run the
same commands, or download `AssistantWorker-Setup` from the
[Windows workflow run](https://github.com/suragms/assistant-worker-ai/actions/runs/51761187302) of the
last code change.
