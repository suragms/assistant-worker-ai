# Phase 8 delivery report

Branch `feature/phase8-personal-ai-operating-system`, from `3892ea9`. Not merged, no pull request.

## 1. Initial audit
[PHASE8_AUDIT.md](PHASE8_AUDIT.md). Memory, search, planner, workflows and permissions already existed, so
this phase added the missing parts on top of them.

## 2. Personal context
The existing memory, with a `skills` category. A guess that disagrees with what the user said is now kept
beside it for them to settle (**Use the new one** / **Keep mine**). `personal` → `profile` shows confirmed,
guessed and disputed apart. Sources, confidence, expiry, history and deletion are unchanged.

## 3. Workspace intelligence
One search now also covers tasks, notes and goals. Identical listed documents can be found.
Only listed projects, listed documents and folders the user names are read.

## 4. Project intelligence
`core/knowledge/project_intel.py`: technologies, README, tests, TODO count, uncommitted files, days since the
last commit, overdue tasks and goals. A review puts the neediest project first with the evidence. Discovery
lists likely projects one level inside a named folder and adds nothing.

## 5. Planning
Goals with milestones and dates, a seven-day view that marks full days, and changing a task's date.
External calendar events still need approval.

## 6. Knowledge graph
`core/knowledge/graph.py` works links out when asked (projects, technologies, documents, goals, tasks,
events, conversations, people). Nothing extra is stored, so deleting a source deletes its links.

## 7. Digital twin
Drafts use the profile, which tells the model to add no skill, experience or achievement that is not listed.
That is an instruction to the model, not a guarantee; read drafts before using them. Nothing is sent
without permission, as before.

## 8. Automation
New workflows: daily startup, project review, professional opportunity. Research and documentation is the
existing research workflow; reports export to Documents.

## 9. Memory
Contradictions are surfaced (above). Recency, importance, consolidation and export already existed.

## 10. Productivity overview
Workspace → Overview: tasks finished, open, overdue and due; goals; commits and workflow runs in the last
7 days; project review; profile; data controls. Time spent is not tracked.

## 11. Security and data
Export (asks first, unencrypted), backup encrypted with Windows DPAPI, restore and delete-everything behind
an on-screen question, undo cleared after deletion. Keys, sign-ins and settings are in none of these.
The data files on disk are not encrypted; passwords, keys, PINs and card numbers are refused from memory,
as before. Personal results count as private: a plan cannot put them into a web search.

## 12. Test results
See the last section of this file.

## 13. Known limitations
- Search is by words unless search by meaning is on. Paraphrases such as “where do I live” miss a fact
  stored as “city” in the unified search (the memory lookup itself does find it).
- Job comparison matches a fixed list of technology names and the user's skill names.
- Project review and the Overview page read folders on the interface thread; many large projects would
  make it pause.
- Relationship links by name can be wrong and are labelled as weaker.
- Data files are plain JSON in the user's profile; only keys, sign-ins and backups are encrypted.
- Not tried by hand on a real Windows desktop; no live AI provider was used in testing.

## 14. Recommended Phase 9
1. Use it for a week and note what the project review and job comparison get wrong.
2. Run the project review and Overview figures in the background.
3. Search by related words in the unified search.
4. Encrypt the data files at rest with DPAPI, with a tested way back.
5. Sign the installer (still open from Phase 5).

## Actual results

At `7292890`:

- Windows (GitHub Actions): 1415 passed, 3 skipped; installer package job passed.
- Quality workflow (lint, types, security scan, dependency audit): passed.
- Linux: all pass except `test_offline_intent_routing_and_confirmation_gate`, which expects Windows and
  failed there before this phase too. Smoke test exit 0.

Evaluations (`python -m evals.run`). The datasets are small and written by the developer, so these say how
these cases went and no more.

| Measure | Passed |
|---|---|
| Offline command recognition | 33 of 36 |
| Memory: right fact first | 19 of 22 |
| Memory: right fact in top three | 22 of 22 |
| Feedback classification | 20 of 20 |
| Secrets kept out of memory | 18 of 18 |
| Unsafe plans refused, safe ones allowed | 16 of 16 |
| Failure recovery | 6 of 6 |
| Unified search: right item first | 12 of 14 |
| Unified search: right item in top three | 12 of 14 |
| Job description compared correctly | 5 of 5 |
| Guesses never override what was said | 5 of 5 |

Task completion quality with a live AI provider was not measured.
