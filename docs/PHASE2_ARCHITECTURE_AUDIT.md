# Phase 2 architecture audit

Audited: commit `66ee9b8`. Windows desktop assistant in Python 3.11 with PyQt6,
Gemini Live for voice, and OpenAI, Claude or Ollama for text. Security findings
are in [PHASE2_SECURITY_AUDIT.md](PHASE2_SECURITY_AUDIT.md); the work order is in
[PHASE2_IMPLEMENTATION_PLAN.md](PHASE2_IMPLEMENTATION_PLAN.md).

## Size and layout

About 48,000 lines of Python.

| Part | Files | Lines | Holds |
|------|------:|------:|-------|
| `core/` | 64 | 12,300 | Agent runtime, gate, screen context, providers, offline voice |
| `actions/` | 23 | 11,000 | The tools the model calls |
| `widgets/` | 45 | 7,600 | Interface parts |
| `tests/` | 34 | 6,300 | Tests |
| `main.py` | 1 | 3,000 | Live session, tool dispatch, background tasks |
| `ui.py` | 1 | 3,300 | Main window |
| `memory/`, `dashboard/` | 5 | 1,700 | Memory and settings, phone control |

`main.py` and `ui.py` each do many jobs. They are left as they are: splitting
them is not needed for Phase 2 and would risk working behaviour.

## How a request flows

1. **Voice:** microphone → `main.py` `_listen_audio` → Gemini Live → tool call →
   `_execute_tool` (resource limit, Stop check) → `_execute_tool_impl`.
2. **Typed or phone:** `_on_text_command` → Stop/Pause words → local commands
   (`AgentRuntime.local_text`) → another provider (`core/providers/`) or the Live
   session or the offline handler.
3. **Tool dispatch:** eight tools are written inline in `main.py`; the rest are
   found in `actions/` (`core/action_loader.py`) and run through
   `core/legacy_policy.py`; plugins (`core/plugin_loader.py`) run directly.
4. **MCP:** `core/mcp_server.py` offers `desktop_agent` only, over stdio, and can
   approve nothing.

## Two ways to act on the desktop

| | `desktop_agent` | Older tools |
|--|--|--|
| Code | `core/agent_runtime.py`, `core/action_executor.py` | `actions/*.py` behind `core/legacy_policy.py` |
| Observes first | yes | screen sharing checked for some |
| Target | a named control | free parameters, coordinates |
| Approval | by classified risk | a fixed list of tool and action names |
| Verifies | yes, never repeats to check | no |

The first is sound. Most security findings are in the second.

## Dependencies

No import-time cycles. Four cycles exist through imports inside functions:
`screen_context`↔`windows_context`, `action_executor`↔`agent_actions`,
`agent_runtime`↔`browser_agent`, `autostart`↔`windows_startup`.

## Duplicates, unused code and inconsistencies

- **Two task state machines.** `AgentRuntime` runs plans in the app.
  `core/agent_session.py` is a second one, used only by tests and a benchmark
  script. Its retry rule treats most actions as safe to repeat
  (`core/agent_actions.py:194-203`), including moves, renames and clicks.
- **Two pause/cancel latches:** `TaskControl` and `CancellationToken`.
- **A second connection manager.** `core/gemini_live_connection.py` is used only
  by its test and a stress script; `main.py` has its own reconnect loop.
- **Not imported by the app:** `configure_json.py`, `patch_llm.py`,
  `core/installer.py`, `core/llm_client.py`, `core/screen_capture.py`,
  `core/target_resolver.py`, `core/thread_diagnostics.py`,
  `core/windows_uia.py`, and eight widgets (`action_highlight`, `agent_overlay`,
  `avatar_widget`, `control_bar`, `conversation_panel`, `greeting_overlay`,
  `mic_button`, `suggestions_bar`). Several have tests. Nothing is deleted in
  Phase 2 without your say.
- **Unused key readers:** eight tools define `_get_api_key` that reads the
  program folder. None of them is called; all calls go through
  `core/gemini.py`, which reads the real settings file.
- **"planner"** means the to-do list (`core/planner.py`), not task planning.

## Tests

- Linux container: 452 passed, 15 skipped (Windows only), 1 failed. The failure
  is `test_hybrid_mode.py::test_offline_intent_routing_and_confirmation_gate`,
  which needs `os.startfile` and fails on `main` too.
- Windows CI on the same code: 467 passed, 1 skipped.
- Line coverage on Linux: 51%. The riskiest code is the least tested:

| Module | Coverage |
|--------|---------:|
| `actions/file_processor.py` | 4% |
| `actions/game_updater.py` | 7% |
| `actions/file_controller.py` | 9% |
| `actions/code_helper.py`, `dev_agent.py`, `desktop.py` | 11–12% |
| `actions/computer_control.py`, `computer_settings.py`, `browser_control.py` | 16–18% |
| `core/providers/bridge.py` | 32% |
| `memory/memory_manager.py` | 47% |
| `core/action_executor.py`, `core/agent_actions.py` | 86–95% |

## Requirements, packaging, CI

- Pinned requirements split by feature, with hashed Windows lock files.
- PyInstaller (`AssistantWorker.spec`) and Inno Setup (`installer/`).
- `.github/workflows/windows.yml`: tests, build, silent install, self-check and
  a normal start. Actions pinned by commit, read-only permissions.
- In the built app `sys.executable` is the app itself, so `code_helper` and
  `dev_agent` cannot run Python files or `pip` with it
  (`actions/code_helper.py` `_run_file`, `actions/dev_agent.py:252-300`).
  From reading the code.

## Configuration, credentials, storage

- Settings and keys: one JSON file, `…\AssistantWorker\config\api_keys.json`,
  plain text. Written without a temporary file; a damaged file reads as empty
  and is then overwritten.
- Memory: `…\AssistantWorker\memory\long_term.json`, same two weaknesses
  (reproduced: after a damaged read, the next save lost the stored name).
  `update_memory` reads, changes and writes without holding its lock.
- Recall is keyword matching; there is no expiry, export or per-item search
  beyond the memory window.

## External services

Gemini (Live and REST), OpenAI-compatible endpoints, Anthropic, Ollama, web
search, YouTube, Open-Meteo, ElevenLabs (optional voice), speech model downloads.

## Gaps against the Phase 2 brief

| Area | Present | Missing |
|------|---------|---------|
| Orchestration | Verified plans, Stop, Pause, Continue (`AgentRuntime`) | Task identity and states, persistence, recovery after restart, one record of what was verified |
| Memory | Categories, recency, keyword recall, forget | Working and task memory, importance, duplicates, expiry, export, sensitive-data rules, safe writes |
| Providers | Four providers, safe errors, history | Capability and health checks, error classes, retry with backoff, one place that says which provider is active |
| Recovery | Reconnect with resumption, offline fallback | Error classes, retry rules, interrupted-task recovery |
| Security | Confirmation gate, verified agent | See the security audit |
| Voice | Streaming, interrupt button, wake word, push to talk, device choice, reconnect | Interrupting by voice is off until tried on real hardware (`core/echo.py`) |
| Desktop and browser agent | Accessibility tree, wrong-window protection, verification | Narrow browser verification, no retry of a stale element |
| Performance | ECO, BALANCED, PERFORMANCE modes; benchmarks in `reports/` | New measurements for Phase 2 |
