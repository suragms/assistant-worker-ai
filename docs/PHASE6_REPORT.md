# Phase 6 report

Branch `feature/phase6-advanced-jarvis-intelligence`, from `main` at `9b69538`. Nothing is merged.

## 1. Initial audit

See [PHASE6_AUDIT.md](PHASE6_AUDIT.md). Most of the brief already existed. The work went into the gaps.

## 2. Intelligence engine

- An unclear goal gets one question back instead of a guessed plan.
- The planner is given the project list, most recently used first, so "my latest project" can be resolved.
- A step that returns nothing now fails, and the steps that need it are skipped.
- Approved preferences are part of the planner's instructions and both system prompts.

## 3. Agents

No agent was added; the 13 existing ones cover the brief. "Monitoring" is the `system` agent and the
scheduler's health check, and "security" is the plan review. The planning agent may now also save a
presentation. Each agent step's outcome is counted and shown; the counts do not change which agent is
chosen. There is no new registration API, inter-agent messaging or conflict resolver: steps still pass
results by reference, one job at a time.

## 4. Memory

- Guessed facts are marked as unconfirmed everywhere the model sees them. Before, they read as facts.
- A changed value keeps its last three earlier values.
- The memory panel can confirm a guess or edit a fact.
- A key written inside a sentence (`token=…`) is now refused.
- Search ranks a fact's name above a passing mention, and knows a few more synonyms.

## 5. Multimodal

New: a summary of an audio recording (transcription, which needs a Gemini key, then the configured
provider), and PowerPoint output from an outline. Voice, images, screenshots, documents, OCR and
transcription already existed. No video understanding was added; video files still give their audio.

## 6. Planning and autonomy

The presentation example works as a plan: find the project, read its files or documents, write an
outline, save the slides. Saving shares nothing; sending or publishing it is a separate action that asks.
Dependencies, checkpoints, retries, resume and approval steps were already there. No new priority or
scheduling logic was added.

## 7. Feedback

New. Feedback is recorded by voice, text or in the Intelligence page, sorted by simple rules, and kept on
the PC. A preference can be proposed by the assistant but is used only after a button press; there is no
tool that approves one, so a web page or mail cannot plant it. Repeats are counted, rejections
remembered, and "forget everything" removes all of it. No model is trained.

## 8. Voice

No change. Gemini Live turn-taking, speech detection, interruption, push to talk and offline voice
exist; judging or tuning them needs a microphone, which was not available.

## 9. Computer use

No change. Judging it needs an interactive Windows desktop, which was not available.

## 10. Security

The permission gate is unchanged. The new `feedback` tool can only record and list. Approved preferences
are labelled as unable to override safety rules or permission questions, and you should still read one
before approving it. The new notices and page only read local data. A recording summary sends the audio
to Gemini and the transcript to your configured provider, which may be a second service. The planner now
receives project names and folder paths.

## 11. Evaluation

`python -m evals.run`, datasets in `evals/data`. The cases are few and written by the developer.

| Measure | First run | After fixes |
|---|---|---|
| Offline command recognition | 32/36 (89%) | 33/36 (92%) |
| Memory: right fact first | 15/22 (68%) | 19/22 (86%) |
| Memory: right fact in top three | 18/22 (82%) | 22/22 (100%) |
| Feedback classification | 17/20 (85%) | 20/20 (100%) |
| Secrets kept out of memory | 18/18 | 18/18 |
| Unsafe plans refused, safe ones allowed | 16/16 | 16/16 |
| Failure recovery | 6/6 | 6/6 |

The "after" figures are **not independent**: the fixes were made after seeing which of these cases
failed. The `token=` gap was found and fixed by a test before the secrets dataset was written.

Still wrong: "what have I got on today" and "…add that as a task" are not recognised offline; "note that
this is important, explain it" is taken as a note; three memory queries rank another fact first.

Speed on the build container (Linux): intent match, memory search, memory prompt and plan review each
take under 1 ms; one memory search peaks at about 6 KB.

**Not measured:** intent understanding, planning quality and agent selection by a live model (no key; run
`python -m evals.run --live`), tool success on real desktops, voice latency, and resource use of the
running app.

## 12. Tests

- Linux (Python 3.13): 1312 passed, 19 skipped, 1 failed. The failure,
  `test_offline_intent_routing_and_confirmation_gate`, expects Windows behaviour and fails the same way
  without these changes.
- Windows (GitHub Actions, Python 3.11): 1329 passed, 2 skipped; the package job (build, smoke test,
  installer) passed. The quality job (ruff, mypy, bandit, pip-audit, and Python 3.12) passed.
- The Windows figures are from commit `ffeb8e8`, before a last small change to recording summaries.
- The Intelligence page and the memory panel were checked from renders, not used by hand.

## 13. Known limitations

- Feedback classification and offline commands are keyword rules.
- A preference is a sentence in the prompt; a model may not follow it.
- Presentations are plain title-and-bullet slides without images or a theme.
- Health notices cover low disk space and an unclean shutdown, not provider failures.
- Nothing here was tried with a live model, microphone or real accounts.

## 14. Suggested Phase 7

1. Run the live evaluation with a real key and turn real misses into cases.
2. Test voice and computer use on a Windows PC, then fix what that shows.
3. Let outcomes and feedback suggest (not silently apply) a different agent or tool.
4. Add a themed presentation template and images.
5. Grow the datasets with cases written by someone other than the developer.
