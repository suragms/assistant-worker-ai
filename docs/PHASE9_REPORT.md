# Phase 9 report: self-diagnosis, improvement and engineering help

Built on `cb1fa8e`. Nothing here retrains an AI model. "Improvement" means counting what happened
and changing a saved workflow when you say so.

## 1. Starting point
See [PHASE9_AUDIT.md](PHASE9_AUDIT.md): what existed and what was missing.

## 2. Reasoning
The plan → rule review → execute pipeline stays. Added: after a planned goal, one more question to
the model asks whether the result meets the goal. It is shown as the AI's own judgement, not proof.
Private model reasoning is not shown.

## 3. Self-improvement
- Each agent step is recorded: workflow, agent, tool, outcome, error code, seconds, tries. Not what
  was asked or returned.
- Recurring failures, slow steps and frequent retries are found from three or more runs.
- The one automatic proposal: remove a read-only step that repeats an earlier one with nothing
  changed in between. It needs your yes, keeps the earlier version and can be rolled back.
- If a changed workflow succeeds less often or gets much slower, rollback is suggested.

## 4. Coding help
- Project scan for syntax errors and risky patterns, ordered by seriousness, with a plan.
- A change that would land on the main branch is written on a new `assistant/…` branch, named in the
  question you answer. Uncommitted work is left as it is. Nothing is committed, pushed or merged.

## 5. Debugging
Error messages and stack traces are sorted into kinds, with "Confirmed" (said by the message or
checked in the project) apart from "Possible causes, not checked". Repeated log errors are grouped.
No fix is applied.

## 6. Self-diagnosis
Checks of the AI provider, stored data, memory, services, background work, agents, voice, resources
and last start-up, each with a status and advice, and a history of 50 runs. Recovery runs only when
asked: it sets damaged data files aside and removes old temporary files.

## 7. Workflow efficiency
Median time, failures and retries per tool; before/after comparison for a changed workflow.

## 8. Providers
A daily request limit per service (Settings → AI provider), checked before sending. Fallbacks can be
a comma list in the config, tried in order. Reply times and failures are counted for documents,
research and planning.

## 9. Research
"Sources disagree" lists a point only when quotes from two different sites are really in the pages.

## 10. Testing help
Failures sorted by kind; running the tests twice to find unreliable ones; Python files no test
names; a coverage figure only when `coverage.xml` exists, with its date.

## 11. Security
New actions that change something ask on screen. Keys are redacted from analyses and never repeated
by the scan. Recorded runs hold no content and are included in export and delete. Asking about the
app's log sends its repeated error lines, keys removed, to your AI service.

## 12. Benchmarks
`python -m evals.run`. Baseline: the same script at `cb1fa8e`.

| Measure | Baseline | Phase 9 |
|---|---|---|
| Offline command recognition | 33/36 | 33/36 |
| Memory: right fact first / top three | 19/22, 22/22 | 19/22, 22/22 |
| Search everything: first | 12/14 | 12/14 |
| Feedback, secrets, plan safety, recovery, jobs, conflicts | all passed | all passed |
| Error kind named from its message (new) | none | first run 14/20, after fixes 20/20 |
| Seeded faults found, clean code left (new) | none | first run 11/14, after fixes 12/14 |

The "after fixes" scores are on cases the code has now seen, so they are not a measure of how it does
on new errors. The scan still misses an off-by-one and an unclosed file. No existing measure
improved, and none got worse.

## 13. Test results (Linux, Python 3.13)
1438 passed, 21 skipped, 1 failed. The failure,
`test_offline_intent_routing_and_confirmation_gate`, expects Windows and failed before this phase.
ruff, mypy (114 files), bandit (medium and above) and the smoke start passed.

Windows (GitHub Actions, commit `ae4adb7`): 1457 passed, 3 skipped, 0 failed; the installer build,
quality checks and next-Python job passed.

## 14. Limits
- No operating-system sandbox: an approved test run has your account's rights.
- Providers are not chosen by task difficulty, context size or price, and are not benchmarked.
  The limit counts requests, not money, and does not cover live voice.
- Tool choice, coding success and reply speed with a real AI are not measured.
- Workflows are the only versioned strategy.
- The debugger and scan work on patterns; they do not run or understand the program.
- No testing with a live AI service or by hand on a Windows PC.

## 15. Suggested next phase
Run tests in an isolated container or Windows Sandbox; a small set of live tasks to measure tool
choice and coding success; choosing a provider by measured latency and capability.
