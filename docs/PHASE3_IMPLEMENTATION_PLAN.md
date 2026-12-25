# Phase 3 implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans, task by task.

**Goal:** Add research, coding, document, multi-agent, workflow and proactive abilities to the
existing app, behind its existing permission gate.

**Architecture:** New packages under `core/` hold the logic with no Qt in them. Each ability reaches
the model as an `actions/*.py` tool that goes through `core/legacy_policy.py`, so nothing gets a way
around the gate. Long work runs as a cancellable job. One "Workspace" window shows and controls it.

**Tech stack:** Python 3.11, PyQt6, the providers already there. No new runtime dependencies.

**Spec:** the Phase 3 brief. Branch `feature/phase3-advanced-jarvis`, from `main` at `3f64dbd`.

## Audit of what Phase 2 really delivers

Checked by reading the code and running the suite on `3f64dbd`: Linux 895 passed, 19 skipped,
1 failed (the known Windows-only test). Windows 913 passed, 2 skipped (the same tree, PR #4).

| Area | Works today | Missing for Phase 3 |
|---|---|---|
| Permission gate | One gate, on-screen Allow only, outside text marked | No way to wait for an answer (needed by plans and workflows) |
| Tasks | Desktop plans recorded, resumed, skipped, cancelled | Only desktop steps; no other agents, no background jobs |
| Memory | Dedupe, expiry, importance, export, forget, privacy filter | No provenance, confidence, projects, semantic search; only the last session note is kept, and it is consumed |
| Research | One web search, or Gemini grounding | No sources kept, no citation check, no comparison, no export, no history |
| Coding | `dev_agent` builds new projects; `code_helper` single files | Cannot work in an existing repository; no git; no review step |
| Documents | `file_processor` summarises one file | No library, search, cited answers, comparison, table export. **CSV and Excel analysis fails in the installed app**: it needs `pandas`, which both build specs exclude |
| Workflows | Saved desktop routines | No editing, scheduling, history, checkpoints or templates |
| Proactive | Startup briefing; the model speaks after silence | No quiet hours, no off switch for it, no de-duplication |
| Voice | Gemini Live streams both ways | No streaming for OpenAI/Claude/Ollama; barge-in built but not wired |
| Computer use | Observe, act, verify on UIA controls | No list of open windows to choose from |
| Interface | Conversation, planner, memory, settings sheets | No view of agents, jobs, research, code, workflows or permissions |

## Global constraints

- Never weaken the gate, `untrusted` wrapping, file safety or verification.
- No new runtime dependency. No new pinned versions.
- Existing settings, memory files and tools keep working unchanged.
- Nothing is sent to a provider the user did not choose; offline voice mode sends nothing.
- A provider answer is data: it cannot add tools, permissions or agents.
- Results name the provider that answered.
- Mocked tests are reported as mocked.

## Review focus

1. A web page or repository file that tells the model to run or send something: it stays data.
2. A research URL that resolves to the PC itself or the home network: refused, redirects too.
3. A repository whose git settings run programs: nothing is run in it without a yes.
4. An edit to a file the user has uncommitted work in: their lines survive, and they are told.
5. A scheduled workflow that needs a yes while nobody is there: the step is not run, and it says so.

## Tasks

Each task is test-first, ends in a commit, and leaves the suite passing.

1. **Foundations.** `core/llm_task.py` (`ask(prompt, system) -> Answer(text, by)`), `core/jobs.py`
   (`JobManager.start(kind, title, work) -> Job`; cancel, progress, structured errors),
   `core/approvals.py` (`ask_and_wait(title, detail, cancelled) -> bool`), `confirm.request`
   gains `report` and `declined`. Tests: `tests/test_jobs.py`.
2. **Knowledge.** `core/knowledge/`: BM25 search, quote checking, projects, conversation notes,
   unified recall, context engine, opt-in semantic search; memory `source`/`confidence`.
   Tests: `tests/test_knowledge.py`.
3. **Documents.** `core/documents/`: extraction with locations, library of chosen files, cited
   answers, tables, data analysis without pandas, comparison, Markdown and PDF export;
   `actions/documents.py`; `file_processor` data actions use it. Tests: `tests/test_documents.py`.
4. **Research.** `core/research/`: guarded fetch, readable text, credibility, duplicates, claims
   checked against quotes, report, history; `actions/research.py`. Tests: `tests/test_research.py`.
5. **Coding.** `core/coding/`: inspect, search, errors, dependencies, plan, edit, approve, test,
   review, report, git with approval, pull request text; `actions/coding.py`.
   Tests: `tests/test_coding.py` with real git repositories.
6. **Agents.** `core/agents/`: registry with a tool allowlist per agent, planner, risk review,
   orchestrated run as a job; `actions/agent_team.py`, `actions/email_draft.py`,
   `actions/calendar_events.py`. Tests: `tests/test_agents.py`.
7. **Workflows and proactive.** `core/workflows/` (store, run, schedule, templates, history),
   `core/notifications.py` (quiet hours, limits, de-duplication); `actions/workflows.py`.
   Tests: `tests/test_workflows.py`.
8. **Voice and computer use.** Streamed replies for the other providers, spoken by sentence;
   barge-in as an opt-in setting; `list_windows`. Tests: `tests/test_streaming.py`.
9. **Workspace window.** `widgets/workspace/`, one page per area, header button and Ctrl+Shift+W.
   Tests: `tests/test_workspace.py`, and pictures checked by eye.
10. **Security review, regression tests, reports, Windows build, diff review.**

## Left out on purpose

- **Mailbox and online calendar sync.** Both need account credentials and a choice of service from
  the user. Email is drafted and opened in the mail program; the calendar is local with `.ics`
  import and export.
- **Semantic search by default.** It sends the searched text to the provider, so it is a setting.
