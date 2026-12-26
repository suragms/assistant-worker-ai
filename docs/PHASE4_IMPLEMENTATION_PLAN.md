# Phase 4 implementation plan

Branch `feature/phase4-enterprise-integrations`, from `main` at `511bb0c` (Phase 3 merged).

**Spec:** the Phase 4 brief.

## Audit

Baseline on `511bb0c`, Linux: 1088 passed, 19 skipped, 1 failed (the known Windows-only test).
The same code passed on Windows (1106 passed, 2 skipped).

| Area | Today | Missing for Phase 4 |
|---|---|---|
| External services | None. Email is a local draft, the calendar a local file, web search and research work | Every account integration, OAuth, token storage, connection status |
| Secrets | API keys encrypted with Windows DPAPI; logs redacted | A store for account tokens |
| Gate | One gate, on-screen Allow only | Rules for account reads and writes |
| Workflows | Saved steps, schedules, checkpoints, cancel | Pause, retry, resume after failure or restart, service steps |
| Productivity | Briefing from the planner and local calendar | Mail, meetings, priorities, follow-ups, deadlines |
| Interface | Workspace window | Services, daily dashboard, pause and resume, activity log |
| Storage and APIs | JSON files; no database; a small server for phone control | Nothing needed |

**Overlaps found, left as they are:** `core/orchestration` records desktop plans and `core/agents`
runs agent plans; `core/routines` replays desktop actions and `core/workflows` runs tool steps. Each
pair has different safety checks, so merging them is its own piece of work.

**Risks:** a token sent to the wrong host; a write done twice after a retry or restart; what was
approved differing from what is sent; mail or page text steering a later step; private content left
on disk; testing only against stand-ins.

## Design

- `core/integrations/`: one interface (connect, health, capabilities, permissions, execute, errors,
  log, disconnect). Services are files in `core/integrations/services/`, found at start, so a new one
  touches nothing else.
- Accounts (Google, Microsoft, GitHub, Slack, Notion) hold the sign-in. Each service is off, read,
  or read and write. Only the permissions for that level are requested.
- Google and Microsoft use OAuth 2.0 with PKCE on a loopback address. GitHub uses the device flow or
  a fine-grained token. Slack and Notion take a token: their OAuth needs a secret on a public server.
- One HTTP function: HTTPS to the service's own hosts only; reads retry, writes never do.
- One tool, `services`. Reads run; every write asks, showing the real recipient or item, and sends
  exactly what was shown. There is no permanent delete, merge, or purchase.
- Workflows gain pause, retry of reads, and resume from a saved state that is encrypted.

## Tasks

Test-first, each ending in a commit with the suite passing.

1. Framework: `tests/test_integrations.py`.
2. Connectors, checked against the published API descriptions: `tests/test_connectors.py`.
3. Workflow engine and agents: `tests/test_workflow_recovery.py`.
4. Productivity: `tests/test_productivity.py`.
5. Workspace pages: `tests/test_workspace.py`, pictures checked by eye.
6. Security tests, build, documentation, report.

## Review focus

1. A mail or message that says "send this to …": it stays data and cannot choose a recipient.
2. An expired or revoked token: one refresh, then a clear "reconnect", never a loop.
3. A write that times out: reported as unknown, not sent again.
4. The app closing mid-run: resume does not repeat a write.
5. A service that returns something unexpected: a plain error, no token or address in it.
