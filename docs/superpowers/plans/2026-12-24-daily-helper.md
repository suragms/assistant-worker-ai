# Daily helper: implementation plan

**Goal:** implement `docs/superpowers/specs/2026-12-24-daily-helper-design.md`.
**Constraints:** no new dependencies; Python 3.11+; atomic JSON writes under the user data folder;
existing confirmations untouched; Windows-only calls are covered with fakes.

| Task | Files | Proved by |
|---|---|---|
| 1. Provider context and history | `core/providers/{context,history,chat_agent,bridge}.py`, `main.py` | `tests/test_chat_memory.py` |
| 2. Planner store | `core/planner.py` | `tests/test_planner.py` |
| 3. Reminders | `actions/reminder.py` | `tests/test_reminders.py` |
| 4. Planner tool, weather, briefing | `actions/planner.py`, `core/weather.py` | `tests/test_planner.py` |
| 5. Offline phrases | `core/planner_commands.py`, `core/offline_fallback.py` | `tests/test_planner_commands.py` |
| 6. Planner screen, clear history | `widgets/planner_dialog.py`, `widgets/window_header.py`, `ui.py` | `tests/test_planner_dialog.py` |
| 7. PC control | `core/agent_runtime.py`, `core/windows_context.py`, `actions/desktop_agent.py` | `tests/test_input_actions.py` |
| 8. Packaging and docs | specs, `README.md`, `CHANGELOG.md` | full suite |

**Review focus:** two reminders in the same minute; clearing history mid-request; ambiguous or
missing times; a damaged planner file; clipboard changes between approval and paste.
