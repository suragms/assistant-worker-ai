# Phase 4 architecture

```mermaid
flowchart TD
    Say[Voice, text, Workspace] --> Tools[services / productivity / agents]
    Tools --> Gate[Gate: reads run, writes ask]
    Gate --> Manager[integrations.manager: level, prepare, perform, log]
    Manager --> Services[services/*.py]
    Services --> HTTP[http.py: HTTPS to the account's hosts only]
    Manager --> Vault[vault.py: encrypted sign-ins]
    Manager --> Audit[audit.py: what, never contents]
    Plans[agents.orchestrator] --> Gate
    Plans --> Checkpoint[checkpoint.py: unfinished runs, encrypted]
```

| Part | Role |
|---|---|
| `core/integrations/` | The one interface: connect, health, capabilities, permissions, prepare, execute, disconnect |
| `actions/services.py` | The `services` tool |
| `core/productivity.py`, `actions/productivity.py` | Briefing, inbox, meetings, priorities, follow-ups, deadlines, project progress. Reads only; reuses the planner, memory and local calendar |
| `core/agents/` | A `messaging` agent; service operations for others; pause, read retry, resume |
| `core/workflows/` | Resume; watching accounts on its own thread |
| `widgets/workspace_accounts.py` | Today and Services pages |

**A change** goes: check the service's level → `prepare` looks up what is needed and returns the
lines to show plus the pinned values → the on-screen question → `perform` checks the level again and
sends exactly the pinned values → logged.

**A new service** is one file in `core/integrations/services/`; the agent runtime does not change.

No database was added. New data is JSON files written through `core/safe_store`. The overlaps noted
in the audit (`core/orchestration` and `core/agents`, `core/routines` and `core/workflows`) are left
as they were.
