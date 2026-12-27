# Developer guide

## Layout

| Path | What |
|---|---|
| `main.py`, `ui.py` | Voice session and tool dispatch; the main window |
| `actions/` | One file per tool, found at start through its `TOOL` entry |
| `core/legacy_policy.py` | The gate every tool call passes: run, refuse or ask |
| `core/agent_actions.py`, `agent_runtime.py` | Typed desktop actions with verification |
| `core/agents/`, `core/workflows/`, `core/jobs.py` | Plans, saved workflows, background jobs |
| `core/integrations/` | Connected services; one file per service |
| `core/providers/` | OpenAI, Claude, Ollama; `core/gemini*` for Gemini |
| `memory/`, `core/knowledge/` | Facts, conversation notes, projects |
| `core/safe_store.py` | Atomic JSON; there is no database |
| `core/diagnostics.py` | Crash records, timings, health report |
| `widgets/` | Panels and the Workspace |

More: [services and workflows](PHASE4_ARCHITECTURE.md), [knowledge and agents](PHASE3_ARCHITECTURE.md).

## Rules that keep it safe

1. A new tool goes through the gate. An operation not listed as safe is asked about.
2. A write sends exactly what was shown, and is not retried after it may have arrived.
3. Text from outside is data (`core/untrusted.py`), shown as plain text.
4. Secrets go through `core/secret_store`; logs through the redacting formatter.

## How a request reaches a tool
There is one path. Gemini Live, the other providers (`core/providers/bridge.py`), and plan and workflow
steps (`core/agents/orchestrator.py`) all end in the action registry, which calls
`core.legacy_policy.guarded_call`. That gate settles the operation, asks on screen where needed, applies
the time limit for reads and records the outcome (`core/observe.py`). `desktop_agent` asks and verifies by
itself. Plugins go through `guarded_plugin`. A new tool needs: its `TOOL` dict in `actions/`, its safe
operations in `legacy_policy._SAFE`, and the agents that may use it in `core/agents/registry.py`.
`core/tool_catalog.py` is made from those, so it needs no entry of its own.

## Run and check

```powershell
py -3.11 -m venv .venv; .\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements-lock-full-windows-py311.txt
python -m pytest -q
pip install -r requirements-dev.txt     # in a second environment if you prefer
ruff check . --exclude reports; mypy
bandit -q -r actions core memory dashboard widgets plugins main.py ui.py theme.py setup.py -ll -ii
pip-audit --disable-pip -r requirements-lock-full-windows-py311.txt --ignore-vuln CVE-2026-137940
```

Re-lock with the `uv pip compile` command written at the top of each lock file; add
`--upgrade-package <name>` to move one package. Building and releasing: [RELEASE.md](RELEASE.md).
