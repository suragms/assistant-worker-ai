# Phase 10 audit

Taken on `main` after Phase 9 (893e42d), from the code and the tests, not from the phase briefs.
"Works" means covered by automated tests; nothing here has been tried by a person on a Windows PC or
against live AI and account services.

## Feature inventory

| Area | State | Notes |
|---|---|---|
| Conversation (voice and typed), Gemini Live, OpenAI, Claude, Ollama | Works | One tool path for all providers |
| Offline voice and local commands | Works | One test of it fails on Linux only (`os.startfile`) |
| Planning, agents, workflows, checkpoints, resume, cancel | Works | `core/agents`, `core/workflows`, `core/jobs.py` |
| Permissions and on-screen approval | Works | `core/legacy_policy.py`, `core/confirm.py` |
| Memory: profile, preferences, facts, history, export, deletion | Works | Importance and recency ranking; guesses marked with lower confidence |
| Search by meaning | Incomplete | Off by default; needs a provider with embeddings |
| Contradictions, goals, projects, relationship map | Works | Counted from stored facts, not judged by a model |
| Screen awareness, OCR of pictures, visual memory | Works | OCR is done by the chosen AI, not locally |
| Video | Incomplete | Summaries only, through the provider |
| Browser and desktop automation | Works in tests | Real Windows control is only covered on the CI machine |
| Gmail, Google Calendar and Drive, Outlook, GitHub, Slack, Notion | Works against stand-ins | Never run against a live account |
| Phone control | Works | |
| Health, recovery, error analysis, improvement proposals | Works | |
| Model choice and fallback | Incomplete | Order set by the user; not chosen by task, price or latency |
| Run history | Incomplete | Only plan steps were recorded (fixed here) |
| Tool declarations (risk, permission, timeout) | Incomplete | Spread over three files, no time limits (fixed here) |
| Dark and light themes, live task progress | Works | |
| OS sandbox for code the assistant runs | Missing | Protection is the approval question |
| Encryption of stored data | Incomplete | Keys, sign-ins and backups are; other files are plain text |

## Faults found and fixed
1. Saying goodbye called `os._exit`: running tasks were not stopped and the next start reported a crash.
2. A runtime lifecycle test sent a real web search.
3. Direct tool requests left no record, so history, health and improvement findings saw only workflows.
4. No tool had a time limit of its own; a hung lookup could stall the conversation.
5. The build file did not name `core.career` and `core.knowledge.graph`, which only tool files import, so
   job comparison and "related items" would fail in the installed app. A test now checks this.

## Architecture
No competing engines were found. `planner_commands` (offline), `agent_team`, the orchestrator and
`agent_runtime` (desktop steps) are different layers, and all tool calls pass the same gate.

## Not imported by the app
`core/llm_client.py`, `core/mcp_server.py` (run on its own by design), `core/screen_capture.py`,
`core/target_resolver.py`, `core/thread_diagnostics.py`, `core/windows_uia.py`, `core/installer.py`,
and several files in `widgets/`. A search of static imports and names found only tests using them.
They are left in place: removing them is the owner's decision.

## Performance
`ui.py` (3,400 lines) and `main.py` (3,300) are the largest files. Project review and health checks
(about 0.1 s each) run on the interface thread.

## Plan
Fix the five faults, add the tool catalogue, test the developer workflow end to end, then document.
Splitting the large files and adding a sandbox are separate pieces of work.
