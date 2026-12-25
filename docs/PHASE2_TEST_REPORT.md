# Phase 2 test report

## Results

The code measured is commit `4b38035`. Commits after it change documentation only.

| Run | Passed | Skipped | Failed |
|---|---|---|---|
| Start of the work (`main`, `66ee9b8`), Linux | 452 | 15 | 1 |
| Branch, Linux | 895 | 19 | 1 |
| Branch, Windows runner ([run 51761187302](https://github.com/suragms/assistant-worker-ai/actions/runs/51761187302)) | 913 | 2 | 0 |

The same Windows run also built the app and the installer, installed it, ran its self-check and
confirmed that a normal start stays open for 15 seconds.

- **Linux:** Python 3.13, Qt offscreen, a temporary user folder, stand-ins for programs the tests
  must not really start. The app targets Python 3.11.
- **Windows:** GitHub's `windows-latest` runner, Python 3.11 with the locked requirements,
  `AW_WINDOWS_TESTS=1`.
- **The one Linux failure** is
  `test_hybrid_mode.py::test_offline_intent_routing_and_confirmation_gate`. It needs
  `os.startfile`, which only Windows has. It fails the same way on `main` and passes on Windows.

## Skipped tests

| Where | Skipped | What they are | Run elsewhere? |
|---|---|---|---|
| Linux | 13 | Windows integration tests (`test_windows_actions.py`, `test_windows_agent.py`): real controls, keys, clipboard, reminders | Yes, on Windows |
| Linux | 6 | COM mode, DPAPI, firewall commands, Windows shortcuts, monitor data, window functions | Yes, on Windows |
| Windows | 2 | Behaviour for systems other than Windows | Yes, on Linux |

## What is new

447 tests: 437 in 14 new files and 10 added to existing files.

| File | Tests | Covers |
|---|---|---|
| `test_action_policy.py` | 80 | What asks first and what runs at once, including plugins |
| `test_provider_reliability.py` | 56 | Error kinds, retries, waits, Stop, connection check, what is shown, the note after Allow |
| `test_launching.py` | 50 | Opening apps, files and addresses; running code; the question shown |
| `test_dev_agent_limits.py` | 46 | The developer agent's folder, packages, approval and attempts |
| `test_secrets_privacy.py` | 42 | Encrypted keys, redaction, what memory refuses |
| `test_orchestration.py` | 38 | Task states, retries, restart, resume, skip, cancel, checks that were already true |
| `test_file_boundaries.py` | 37 | Secret files, links, archives, staying inside folders, not replacing files |
| `test_memory_upgrade.py` | 28 | Old files, importance, expiry, duplicates, related words, export, forgetting, undo, speed |
| `test_after_approval.py` | 19 | Keys going to the right window; reporting what happened after Allow |
| `test_outside_text.py` | 16 | Outside text marked as data |
| `test_voice_reliability.py` | 10 | Stop, lost microphone and speaker |
| `test_safe_store.py` | 9 | Damaged, unreadable and half-written files |
| `test_log_file.py` | 4 | What the log file records and leaves out |
| `test_windows_com.py` | 2 | Screen reading after other libraries are loaded |
| `test_phone.py` (added) | 7 | Signing out, encryption required, firewall rule |
| `test_browser_agent.py` (added) | 3 | Browser clicks without evidence |

## The cases the brief asked for

| Case | Examples of tests |
|---|---|
| Prompt injection | `test_every_tool_result_reaches_the_model_marked_as_data`, `test_outside_text_cannot_forge_the_apps_note` |
| Malicious content | `test_a_monitored_headline_is_data`, `test_archive_members_stay_inside`, `test_a_question_cannot_hide_what_it_shows` |
| Unauthorized approval | `test_plan_validation` (a model-supplied `approved` is rejected), `test_risk_cannot_be_downgraded` |
| Duplicate execution | `test_a_finished_task_cannot_run_again`, `test_a_step_that_may_have_happened_is_never_tried_again` |
| Interrupted tasks | `test_after_a_restart_an_unfinished_task_is_marked_and_nothing_runs`, `test_resume_asks_before_repeating_the_step_that_was_running` |
| Missing API keys | `test_nothing_is_asked_without_a_key`, `test_a_key_that_cannot_be_decrypted_counts_as_missing` |
| Provider failures | `test_errors_are_told_apart`, `test_it_gives_up_after_three_tries` |
| Offline | `test_no_connection_is_told_apart_from_no_answer`, `test_first_launch_offline_setup_and_key_recovery_preserve_settings` |
| Damaged memory | `test_a_damaged_memory_is_kept_aside`, `test_a_failed_write_leaves_the_old_file` |
| Concurrency | `test_concurrent_updates_keep_both`, `test_an_approval_that_beats_a_cancel_is_still_recorded` |

## Changes to tests that existed before

No test was deleted. Two files changed beyond additions:

- `test_panels.py` and `test_lightweight_runtime.py`: four assertions that read a stored key now
  decrypt it first, because Windows stores it encrypted. One assertion was added to check that it is
  encrypted where that is available.
- `test_lightweight_runtime.py::test_literal_action_discovery_never_executes_until_run`: the
  permission gate is switched off inside this one test. It is about loading tools, and the gate now
  asks before a tool it does not know. The gate has its own tests.

## Checks run by hand (Linux)

| Check | Result |
|---|---|
| Browser clicks in real Chromium | A result that appears is verified. One already on the page, or an address already open, is refused before clicking |
| A process killed during step 2 of 3 (stand-in screen), then restarted | The task is reported; `resume task` asks before repeating step 2; after Allow it finishes |
| Log file after logging is started as the app starts it | Tool and answer lines are written, with no file names |

## Not tested

- **No live AI model.** Gemini, OpenAI, Claude and Ollama are stand-ins in every test.
- **No real microphone or speaker**, including unplugging one during a session.
- **No person on a real Windows PC.** The Windows runner is an automated machine.
- The brief's example request (open a report, analyse it, summarise it) from start to end.
- Speed on Windows or a low-end PC.

One existing test (`test_runtime_shutdown_cancels_session_without_reconnect`, also on `main`) starts
real web searches in the background. It passes with or without a network.

## Running the tests

```
python -m pytest -q -rs
```

On Windows, `AW_WINDOWS_TESTS=1` adds the integration tests. **They move the pointer, type and use
the clipboard on the desktop they run on**; the firewall test also needs administrator rights.
