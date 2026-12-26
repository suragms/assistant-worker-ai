# Phase 4 delivery report

Branch `feature/phase4-enterprise-integrations`, from `main` at `511bb0c`. Not merged.

## 1. Initial audit findings

Phases 1 to 3 were in place and their tests passed (Linux 1088 passed, 19 skipped, 1 Windows-only
failure; Windows 1106 passed, 2 skipped). There was no account integration of any kind: email was a
local draft and the calendar a local file. Workflows had no pause, retry or resume. Two pairs of
parts overlap (`core/orchestration` and `core/agents`, `core/routines` and `core/workflows`). Full
table: [plan](PHASE4_IMPLEMENTATION_PLAN.md).

## 2. Features implemented

- An integration framework with permission levels, encrypted sign-ins, health checks and a log.
- Pause, resume, retry of reads, and finishing unfinished runs after a restart.
- A briefing with account data, important mail, meeting preparation, priorities, recommendations,
  unanswered mail, deadlines, project progress, and optional watching of accounts.
- Workspace pages **Today** and **Services**, pause and resume and unfinished runs in **Activity**,
  and a notice when a question is waiting for your answer.
- Ready-made workflows for recruiter mail, the day, repository activity and project documents.

## 3. Integrations completed

Gmail, Google Calendar, Google Drive, Outlook Mail, Microsoft Calendar, GitHub, Slack and Notion.
Operations and setup: [INTEGRATIONS.md](INTEGRATIONS.md). Web search and research already existed
and are unchanged.

"Completed" means built and tested against stand-ins. **None has been run against a live account.**

## 4. Files

56 files before this report. New: `core/integrations/` (with eight connectors), `core/productivity.py`,
`core/agents/checkpoint.py`, `actions/services.py`, `actions/productivity.py`,
`widgets/workspace_accounts.py`, the documents above and seven test files. Changed: the agent
orchestrator and registry, jobs, workflows, the gate (`legacy_policy.py`), file protection, log
redaction, notifications, the workspace, both build specs and the README.
`git diff --stat 511bb0c` lists them all.

## 5. Architecture changes

[PHASE4_ARCHITECTURE.md](PHASE4_ARCHITECTURE.md). No new dependency and no database.

## 6. Security

[PHASE4_SECURITY.md](PHASE4_SECURITY.md), including what is not covered. The closing review found
and fixed four problems:

- the assistant's file tools could read the sign-in and saved-run files;
- an event's description was sent without being shown;
- long Notion text was cut without saying so;
- a plan could put mail or document contents into a web search.

## 7. Tests executed

| Where | Result |
|---|---|
| Windows, GitHub Actions run 51938789661 at `bebc842`, with the opt-in desktop tests | 1257 passed, 2 skipped |
| Same run: build installer, install it, startup check (includes all eight connectors loading) | succeeded |
| Linux | 1239 passed, 19 skipped, 1 failed: `test_offline_intent_routing_and_confirmation_gate`, which needs Windows and fails on `main` too |

Request shapes were checked against Google's discovery documents, GitHub's and Microsoft's published
types and endpoint lists, and the official Slack and Notion clients. That is a check of names and
paths, not of behaviour. CI uses no credentials.

## 8. Known limitations

- No live sign-in or live request has been tried.
- Natural-language planning uses your AI provider and was tested with stand-in replies.
- GitHub support does not change code, branches or pull requests; it opens issues and comments.
- Slack does not read direct messages or save drafts; a message is shown, then posted on your yes.
- Unanswered mail, importance and priorities are rules of thumb.
- Schedules and account watching run only while the app is open.
- Sign-ins are encrypted on Windows only.
- The web-search rule covers plans and workflows, not one-at-a-time tool calls in conversation.

## 9. Configuration needed

For each service you want: your own OAuth client (Google, Microsoft) or a token (GitHub, Slack,
Notion). Steps are in [INTEGRATIONS.md](INTEGRATIONS.md). Nothing goes in environment variables.

## 10. Remaining Phase 4 tasks

1. Connect each service with a real account and fix what that shows.
2. Try the brief's five example requests by voice with your AI provider.
3. Look at the new pages on your own Windows screen.

## 11. Recommended Phase 5

1. Whatever the live trial turns up.
2. Carry the private-data rule into conversation: ask before a search that follows a private read.
3. Fewer set-up steps: a published OAuth app for Google and Microsoft.
4. Running schedules while the window is closed, from the tray.
5. Merge the two overlapping pairs of parts.
6. Code signing for the installer.
