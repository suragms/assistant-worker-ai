# Phase 3 implementation report

Branch `feature/phase3-advanced-jarvis`, from `main` at `3f64dbd`. Not merged.
Results are in `PHASE3_TEST_REPORT.md`, design in `PHASE3_ARCHITECTURE.md`, security in
`PHASE3_SECURITY_REPORT.md`.

## Against the brief

| Priority | State | Notes |
|---|---|---|
| 1 Context engine | Done | Current project, recent notes and related facts; search is by words unless meaning search is on |
| 2 Multi-agent | Done | One orchestrator; agents are limited tool lists, not separate processes |
| 3 Research | Done | Verified, single-source and unsupported claims are separated; PDF and Markdown; history |
| 4 Coding | Done | For existing projects; pull request text is written, the pull request is not opened |
| 5 Workflows | Done, with a limit | Run only while the app is open; schedules are daily, weekdays or weekly |
| 6 Memory | Done | Source and confidence added; conversation notes can be read and deleted |
| 7 Voice | Partly | Replies from OpenAI, Claude and Ollama are spoken as they arrive; barge-in is opt-in and untried on real hardware. No change to speech recognition |
| 8 Computer use | Small addition | A list of open windows; the observe-to-verify path is unchanged |
| 9 Documents | Done | Text in a picture is read by your AI provider, so the picture is sent to it |
| 10 Proactive | Done | Events about to start, tasks due, failed work, repeated steps |
| 11 Interface | Done | One Workspace window; the main screen only gained its button |
| 12 Security | Done | Own review, not an independent audit |
| 13 Tests | Done | See the test report for what is a stand-in |
| 14 Delivery | Done | These documents and the README |

## Left out

- Reading a mailbox or an online calendar, and sending email. They need account credentials and
  your choice of service. Email is drafted; the calendar is local, with `.ics` import and export.

## Fixed along the way

- CSV and Excel analysis did not work in the installed app, which does not include `pandas`.

## Changes

- **New:** `core/agents`, `core/coding`, `core/documents`, `core/knowledge`, `core/research`,
  `core/workflows`, `core/approvals.py`, `core/calendar.py`, `core/jobs.py`, `core/llm_task.py`,
  `core/notifications.py`, `core/speech_chunks.py`, nine tools in `actions/`, `widgets/workspace.py`.
- **Changed:** `main.py`, the permission gate and confirmation, the provider adapters (streaming),
  `actions/file_processor.py`, `actions/desktop.py`, memory manager, header and shortcut, both
  build specs and the smoke test.
- **Dependencies:** none added.
- **Configuration:** three optional switches, listed in the architecture document. No migration
  step; existing files are read as before.
