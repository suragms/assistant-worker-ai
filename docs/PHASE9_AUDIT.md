# Phase 9 audit: what existed and what was missing

Audited at `cb1fa8e` (Phase 8 merged).

| Area | Already there | Missing |
|---|---|---|
| Reasoning | Plan, rule review, execute, safe retries, honest step status | No check of the result against the goal; constraints not stated |
| Self-improvement | Approved preferences; done/failed counts per agent | No run records, recurring-failure detection, proposals, versions or rollback |
| Coding agent | Inspect, plan, diff approval, tests, fix rounds, review, git with a yes | No repository-wide bug scan; changes written on whatever branch is checked out |
| Debugging | Finding the project lines a stack trace names | No classification, confirmed versus possible causes, or log analysis |
| Diagnostics | A readable report, crash logs, tool timings | No checks with a status, recovery advice, safe recovery or history |
| Workflow optimization | Run states | No durations, bottlenecks, comparison or regression detection |
| Providers | One opt-in fallback, request and token counts, key check | No configured limit, no latency record, one fallback only |
| Research | Quoted, corroborated, one-source and unverified findings; credibility notes | Disagreements were not reported separately |
| Testing | Finding and running the project's tests | No failure classes, repeat check, coverage report or untested-module list |
| Observability | Background jobs with progress text | No searchable record of agent, tool, duration and outcome |
| Security | Tool gate, on-screen approvals, untrusted wrapping, secret refusal, log redaction | No operating-system sandbox |
