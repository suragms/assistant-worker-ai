# Phase 3 architecture

Phase 3 adds abilities to the existing app without a second way in. Logic lives in packages under
`core/` with no Qt in it. The model reaches each ability through an `actions/*.py` tool, and every
tool call goes through the same gate as before (`core/legacy_policy.py`).

```mermaid
flowchart TD
    User[Voice, typing or Workspace window] --> Model[Gemini / OpenAI / Claude / Ollama]
    Model --> Gate[Permission gate: legacy_policy + on-screen Allow]
    Gate --> Tools[actions/*.py]
    Tools --> Jobs[core/jobs: background, progress, cancel]
    Jobs --> Research[core/research]
    Jobs --> Coding[core/coding]
    Jobs --> Agents[core/agents orchestrator]
    Agents --> Gate
    Workflows[core/workflows + scheduler] --> Agents
    Tools --> Docs[core/documents]
    Tools --> Know[core/knowledge]
```

## Pieces

| Module | What it does |
|---|---|
| `core/llm_task.py` | One question to the chosen provider; the answer says who gave it |
| `core/jobs.py` | Background work with progress, structured errors and immediate cancel |
| `core/approvals.py`, `core/confirm.py` | Work can stop and wait for the on-screen Allow |
| `core/knowledge/` | Projects, conversation notes, search over them, habits, context for a request |
| `core/documents/` | PDF, DOCX, XLSX, CSV, TXT, MD, JSON; picture text through the provider; cited answers; tables; export |
| `core/research/` | Guarded page reading, claims checked against quotes, reports, history |
| `core/coding/` | Inspect, plan, edit, approve, test, review, report; git with approval |
| `core/agents/` | A list of tools per agent; a plan is checked, then run step by step |
| `core/workflows/` | Saved plans, schedules, run history, templates |
| `core/notifications.py` | On-screen notices with quiet hours, an hourly limit and no repeats |
| `widgets/workspace.py` | One window for activity, research, code, documents, workflows, memory, system, permissions and settings |

## Agents

An agent is not a separate model or process. It is a name with a fixed list of tools and
operations (`core/agents/registry.py`). The orchestrator asks the provider for a plan of at most
eight steps, refuses any step whose agent may not use that tool, and runs the rest through the
gate. This keeps one place where permission is decided and nothing for agents to grant each other.

## Settings and files

New keys in `api_keys.json`, all optional:

| Key | Default | Effect |
|---|---|---|
| `voice_barge_in` | off | Speaking stops the spoken answer (OpenAI, Claude, Ollama) |
| `learn_habits` | off | Records tool names only, to offer saving a workflow |
| `semantic_search` | off | Sends note text to the provider to search by meaning |

Notification settings and quiet hours are stored by `core/notifications.py`. Projects, notes,
documents, research history, workflows and the calendar are JSON files in the user data folder.
Existing memory, planner and settings files are unchanged in shape; memory entries may now carry
`source` and `confidence`.

Schedules run only while the app is open. A run missed by less than six hours runs once.
