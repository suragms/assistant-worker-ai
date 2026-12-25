# Phase 2 Implementation Plan

> **For agentic workers:** use superpowers:executing-plans. Each task is
> test-first and ends with its own commit.

**Goal:** close the security gaps, stop data loss, then add the memory, provider,
recovery and orchestration features of the Phase 2 brief to the existing app.

**Architecture:** extend what is there. One gate (`core/legacy_policy.py`) judges
every model-initiated tool call; the verified agent (`core/agent_runtime.py`)
stays the way to act on the desktop, and task records are added around it. No
second runtime, no new service, no new dependency.

**Tech Stack:** Python 3.11, PyQt6, pytest. Windows features through `ctypes`,
`pywin32` (already required) and built-in tools.

**Spec:** the Phase 2 brief, with `PHASE2_ARCHITECTURE_AUDIT.md` and
`PHASE2_SECURITY_AUDIT.md`.

## Global Constraints

- Branch `feature/phase2-autonomous-intelligence`; never merge into `main`.
- Never weaken observe → validate → classify → approve → act → verify.
- No unrestricted desktop clicking and no unrestricted generated code execution.
- Never repeat an action that is not safe to repeat.
- Never delete or weaken an existing test.
- Existing settings and memory files keep loading.
- No new third-party dependency without a written reason.
- No claim of success without evidence; say what was not tried on Windows.

## Review Focus

1. **Everyday requests start asking permission** (volume, open Chrome, search,
   new note). They must still run at once.
2. **Approved keys land in the wrong window.** They must reach the window they
   were meant for, or not be sent.
3. **A damaged or older settings or memory file.** Nothing may be lost.
4. **Encrypted keys read where they cannot be decrypted** (another PC or user).
   The app starts and asks for the key again.
5. **Web text that imitates the app's own markers.** It stays data.

---

### Task 1: One gate for every tool (SEC-02, 03, 06, 09, 19, 26)

**Files:** modify `core/legacy_policy.py`, `actions/computer_settings.py`,
`actions/file_controller.py`, `core/plugin_loader.py`, `plugins/_template.py`,
`main.py`; create `core/file_safety.py`, `tests/test_action_policy.py`.

**Interfaces — produces:**
- `guarded_call(name: str, parameters: dict, run: Callable[[], str]) -> str`
  (unchanged); it rewrites `parameters` to the values it judged.
- `guarded_plugin(name: str, parameters: dict, run, asks_first: bool) -> str`
- `computer_settings.resolve_action(params: dict) -> tuple[str, object]`
- `file_controller.destination_of(params: dict) -> Path | None`
- `file_safety.runs_on_its_own(path: Path) -> bool`

Rules: a tool and operation not listed as safe asks. Blind coordinate actions
are refused. Restart, shutdown and Wi-Fi keep their own question.

- [x] Failing tests: `test_padded_or_upper_action_still_asks`,
  `test_computer_settings_typing_asks_even_from_a_description`,
  `test_left_click_and_drag_are_refused`, `test_unknown_tool_asks`,
  `test_shutdown_after_update_asks`, `test_replacing_a_file_asks`,
  `test_writing_into_startup_asks`, `test_plugin_asks_unless_it_opts_out`,
  `test_every_computer_setting_is_classified`, and the table
  `test_everyday_requests_run_at_once` (Review Focus 1).
- [x] Implement; run `pytest tests/test_action_policy.py`; commit.

### Task 2: After Allow (SEC-03)

**Files:** create `core/window_focus.py`, `tests/test_after_approval.py`; modify
`core/legacy_policy.py`, `core/confirm.py`, `main.py`.

**Interfaces — produces:** `window_focus.target() -> int | None`,
`window_focus.restore(hwnd: int | None) -> bool`,
`confirm.bind(show, hide, log=None, done=None)` where `done(title, result)`.

- [x] Failing tests: `test_keys_go_back_to_the_window_they_were_meant_for`,
  `test_nothing_is_typed_when_that_window_cannot_be_focused` (Review Focus 2),
  `test_the_result_of_an_approved_action_reaches_the_model`.
- [x] Implement; commit.

### Task 3: Running and opening things (SEC-04, 05, 25)

**Files:** modify `actions/open_app.py`, `video_player.py`,
`browser_control.py`, `code_helper.py`, `file_processor.py`,
`youtube_video.py`, `core/legacy_policy.py`, `core/runtime_environment.py`;
create `tests/test_launching.py`.

**Interfaces — produces:** `open_app.is_app_name(text: str) -> bool`,
`runtime_environment.python_command() -> list[str]` (empty when none; never the
packaged app itself).

- [x] Failing tests: `test_running_code_asks_and_shows_the_file`,
  `test_a_file_changed_after_approval_is_not_run`,
  `test_open_app_asks_for_paths_addresses_and_system_commands`,
  `test_player_opens_media_only`, `test_browser_accepts_web_addresses_only`,
  `test_screen_debug_respects_screen_privacy_and_writes_nothing`,
  `test_packaged_app_does_not_run_itself_as_python`.
- [x] Implement; commit.

### Task 4: File boundaries (SEC-07, 08, 10, 24)

**Files:** modify `core/file_safety.py`, `actions/file_controller.py`,
`file_processor.py`, `code_helper.py`, `flight_finder.py`; create
`tests/test_file_boundaries.py`.

**Interfaces — produces:** `file_safety.is_secret(path: Path) -> bool`,
`file_safety.is_plain_name(name: str) -> bool`.

- [x] Failing tests: `test_secret_files_are_not_read_or_copied` (also
  `name::$DATA`, trailing dot and a link), `test_rename_stays_in_its_folder`,
  `test_archive_members_stay_inside`, `test_reading_the_clipboard_asks`,
  `test_flight_results_name_is_a_plain_name`.
- [x] Implement; commit.

### Task 5: Outside text is data (SEC-01, 18)

**Files:** create `core/untrusted.py`, `tests/test_outside_text.py`; modify
`main.py`, `core/prompt.txt`, `core/confirm.py`, `core/legacy_policy.py`.

**Interfaces — produces:** `untrusted.wrap(text: str, source: str) -> str` with a
random boundary; `untrusted.AppNote(str)` for the app's own messages, which are
the only results left unwrapped.

- [x] Failing tests: `test_every_tool_result_is_wrapped`,
  `test_text_imitating_the_markers_stays_data` (Review Focus 5),
  `test_app_messages_are_not_wrapped`,
  `test_prompt_forbids_following_tool_results`,
  `test_headlines_and_narration_are_quoted`.
- [x] Implement; commit. Push here, so the audits and the critical fixes arrive
  together.

### Task 6: Developer agent, desktop code, wallpaper, scheduler (SEC-11, 20, 21, 27)

**Files:** modify `actions/dev_agent.py`, `desktop.py`, `game_updater.py`;
create `tests/test_dev_agent_limits.py`.

- [x] Failing tests: `test_planned_files_stay_in_the_project`,
  `test_only_plain_package_names_are_installed_into_the_project`,
  `test_only_the_project_program_is_run_without_a_shell`,
  `test_desktop_has_no_generated_code_execution`,
  `test_wallpaper_download_is_https_image_only`,
  `test_update_schedule_runs_as_the_signed_in_user`.
- [x] Implement; commit.

### Task 7: Phone control (SEC-12, 16, 17)

**Files:** modify `dashboard/server.py`, `tests/test_phone.py` (add only).

- [x] Failing tests for signing out, for no server without encryption, and for
  narrow firewall rules that never change the network type.
- [x] Implement; commit.

### Task 8: Secrets and privacy (SEC-13, 14, 15)

**Files:** create `core/secret_store.py`, `memory/privacy.py`,
`tests/test_secrets_privacy.py`; modify `memory/config_manager.py`,
`memory/memory_manager.py`, `core/app_logging.py`, `main.py`.

**Interfaces — produces:** `secret_store.protect(str) -> str`,
`secret_store.reveal(str) -> str` (plain values pass through; Windows DPAPI),
`app_logging.redact(str) -> str`, `privacy.sensitive(key, value) -> str`.

- [x] Failing tests: `test_keys_are_not_stored_readable`,
  `test_old_plain_keys_still_load`,
  `test_a_key_that_cannot_be_decrypted_counts_as_missing` (Review Focus 4),
  `test_all_provider_keys_are_redacted`,
  `test_passwords_and_card_numbers_are_not_remembered`; on Windows only,
  `test_dpapi_round_trip`.
- [x] Implement; commit.

### Task 9: Nothing is lost on a bad write

**Files:** create `core/safe_store.py`, `tests/test_safe_store.py`; modify
`memory/config_manager.py`, `memory/memory_manager.py`.

**Interfaces — produces:** `safe_store.read_json(path, default)`,
`safe_store.write_json(path, data)` (temporary file, then replace; a damaged
file is renamed and kept).

- [x] Failing tests: `test_a_damaged_file_is_kept_aside` (Review Focus 3),
  `test_a_failed_write_leaves_the_old_file`,
  `test_concurrent_updates_keep_both`.
- [x] Implement; commit.

### Task 10: Memory

**Files:** modify `memory/memory_manager.py`, `main.py`, the memory panel;
create `tests/test_memory_upgrade.py`.

Add: importance, expiry, duplicate detection, better ranking, export, forget one
or all from the panel and by voice. Stays JSON: a few hundred short entries do
not need a database or a vector index (record the measurement).

- [x] Failing tests for each, including `test_old_memory_file_still_loads`.
- [x] Implement; commit.

### Task 11: AI providers

**Files:** modify `core/providers/*`, the provider settings and header; create
`tests/test_provider_reliability.py`.

Add: error kinds, bounded retry with backoff for rate limits and server errors
(never for a rejected key), configurable timeout, a connection check, the active
provider shown, no silent change of model or provider.

- [x] Failing tests with a fake transport; implement; commit.

### Task 12: Tasks and recovery

**Files:** create `core/orchestration/` (`task_state.py`, `task_store.py`,
`recovery.py`, `orchestrator.py`), `tests/test_orchestration.py`; modify
`core/agent_runtime.py`, `core/action_executor.py`, `core/agent_actions.py`,
`core/confirm.py`, `core/screen_context.py`, `actions/desktop_agent.py`,
`main.py`.

Each plan becomes a task with an ID, states and one verification record per
step, saved without typed text. A step is retried only when nothing was
attempted, at most twice. After a restart an unfinished task is marked
interrupted; the step that was running is never repeated by itself. Resume,
cancel and status work by voice and text.

Not created, because their jobs exist already: a task planner (the model plans),
a second intent classifier (`AgentRuntime.local_text`, `offline_fallback`), a
second context manager (`screen_context`, `task_memory`), a graph or queue
scheduler (plans are a list and one runs at a time).

- [x] Failing tests for states, persistence, retry limits, interrupted
  recovery, no repeat of a move or click; implement; commit.

As built: plans and saved routines are recorded, single `act` calls are not. "Never repeated by itself"
applies to everything except reading, finding, focusing and waiting: any other
step that may already have happened is asked about on screen first.

### Task 13: Desktop, browser and voice

**Files:** modify `core/browser_agent.py`, others only where a test shows a gap.

- [x] `test_a_browser_click_without_evidence_is_not_verified`; implement.
- [x] Voice: check device loss and interruption paths; change only what can be
  tested here, and record what needs real hardware.

Found and fixed: a click passed its check when the expected result was already
there; Stop on an answer that had fully arrived discarded the next answer; a
microphone that vanished left the assistant silently deaf; a failing speaker
was only printed to the console; with no microphone the session could not
start.

Needs real hardware, so not tried: whether reopening after an unplug finds the
new default device without restarting the app (the sound library reads the
device list once, at start); interrupting by voice (echo from the speakers);
the global push-to-talk key.

### Task 14: Verify and report

- [x] Whole test suite, static checks, Windows build by workflow dispatch,
  benchmarks for the gate, memory search and startup.
- [x] Update `README.md`, `CHANGELOG.md`, `docs/architecture-upgrade.md`,
  `docs/performance-optimization-report.md`; write
  `PHASE2_COMPLETION_REPORT.md`, `PHASE2_SECURITY_REPORT.md`,
  `PHASE2_TEST_REPORT.md`, with what is not done.
- [x] Review the whole diff and search it for credentials.
