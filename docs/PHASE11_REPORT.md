# Phase 11 report: toward a digital employee

Phase 11 is **partly complete**. The gaps with the most use and least overlap were built. What is not built is listed
below. Nothing was tried by a person, on Windows by hand, or against a live AI provider or account: AI replies in the
tests are stand-ins.

1. **Repository audit:** [PHASE11_AUDIT.md](PHASE11_AUDIT.md).
2. **Digital employee:** unchanged. A goal is planned, checked and run by the agent team, with approvals and resumable
   runs; goals and a week plan track dates. Priorities do not start work by themselves.
3. **Specialist agents:** 15. New: reviewer (reads and reviews, changes and runs nothing) and QA (runs tests, changes no
   code). Other roles in the brief were not added because they would have had the same permissions as existing ones.
4. **Development workspace:** no engine change. It already shows the diff before writing, asks before running tests,
   works on its own branch and can undo. New workflows: repository health check, software testing, release checklist.
5. **Research lab:** no change. No dedicated official-documentation search.
6. **Professional automation:** action items and decisions from a transcript. An item is kept only if its quoted words
   are in the transcript; tasks are added only after a yes on screen.
7. **Workspace intelligence:** identical files in a folder are listed. Nothing is moved or deleted.
8. **Decision support:** options, trade-offs, risks and a recommendation, stored with what you chose. A fact is shown as
   confirmed only if its quote is in what you gave or what the app already keeps; a quote shows where a claim came
   from, not that it is true.
9. **Workflow marketplace:** export and import of single workflows, a kept version on each replacement, rollback. There
   is no shared catalogue.
10. **Interface:** Team and Decisions pages; Export and Import on Workflows.
11. **Security:** an imported workflow passes the same agent permission check as a saved one, arrives without a schedule,
    replaces nothing, and importing by voice or chat asks first. Decision results count as your own data, so a plan may
    not send them to a web search. Decisions are in export and delete-my-data. Analysing a decision sends related items
    the app keeps about you to your AI provider.
12. **Test results (Linux):** 1479 tests passed, run as four parts; the one failure is
    `test_offline_intent_routing_and_confirmation_gate`, which needs Windows. Ruff and mypy pass, Bandit reports nothing
    of medium severity or higher, the source smoke test exits 0, and unsafe-plan checks are 22 of 22, including the new
    agents. Other evaluation scores are the same as Phase 10. Not measured: coding task success, research quality and
    latency with a live provider.
13. **Known limitations:** items 2, 4, 5 and 9 above; the meeting and decision features depend on the model quoting
    accurately and drop what they cannot check.
14. **Release readiness:** suitable for a beta test by a person. Not ready to be called a release: the Windows tests and
    build have not been run for this branch, and nothing has been tried by hand.
