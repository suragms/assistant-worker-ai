"""Multi-step plans as tasks: identity, states, saving, bounded retries and recovery."""
import json
import threading
import time
from unittest.mock import Mock

import pytest

from core import confirm
from core.agent_actions import Action
from core.agent_runtime import AgentRuntime
from core.orchestration import Orchestrator, StepState, Task, TaskState, TaskStore, pick_up, recover, this_process
from core.orchestration.task_state import Step
from core.screen_context import Element, ScreenContext, ScreenScope


class Screen:
    """A shared window with some buttons and a field; keeps what was asked of it."""

    def __init__(self):
        names = ("Next", "Back", "Home", "Send")
        self.elements = [Element(str(i), name, "Button", (0, i * 20, 10, i * 20 + 10)) for i, name in enumerate(names)]
        self.elements.append(Element("e", "Search box", "Edit", (0, 200, 10, 210)))
        self.performed = []
        self.typed = None
        self.looks = 0
        self.hidden_for = {}  # name -> how many looks it takes to appear
        self.fail = None

    def observe(self, *args, **kwargs):
        self.looks += 1
        visible = [e for e in self.elements if self.looks > self.hidden_for.get(e.name, 0)]
        return ScreenContext(window_handle=7, active_window_title="Example", visible_elements=visible)

    def perform(self, action, context, element):
        self.performed.append(action.target_str)
        if action.target_str == self.fail:
            raise RuntimeError("The control did not respond.")
        if "text" in action.arguments:
            self.typed = action.arguments["text"]
        elif action.target_str:  # a click brings something new on screen
            self.elements.append(Element(f"done{len(self.performed)}", f"{action.target_str} done", "Text",
                                         (0, 300, 10, 310)))


def step(name, **more):
    return {"type": "ClickElement", "target": name, "verification": "element_present",
            "expected_result": f"{name} done", **more}


def typing(text, target="Search box", **more):
    return {"type": "TypeText", "target": target, "arguments": {"text": text}, **more}


READ = {"type": "ReadWindow", "target": ""}


@pytest.fixture
def asked(monkeypatch):
    """The real confirmation gate, with the question written down instead of drawn."""
    questions = []
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", lambda title, detail: questions.append((title, detail)))
    for name in ("_hide_cb", "_log_cb", "_done_cb"):
        monkeypatch.setattr(confirm, name, None)
    return questions


def allow():
    confirm.resolve(True)
    for thread in threading.enumerate():
        if thread.name.startswith("confirm-"):
            thread.join(10)


@pytest.fixture
def desk(monkeypatch, tmp_path, asked):
    runtime = AgentRuntime()
    screen = runtime.screen.provider = Screen()
    runtime.screen.set_scope(ScreenScope.WINDOW)
    runtime.executor.VERIFY_ATTEMPTS = 2
    runtime.tasks.WAITS = (0, 0)
    runtime.tasks.keep(TaskStore(tmp_path / "tasks.json"))
    monkeypatch.setattr(runtime.executor, "_check_wrong_window_protection", lambda *args: True)
    monkeypatch.setattr(runtime.executor.adapter, "field_value", lambda handle, element: screen.typed)
    monkeypatch.setattr("webbrowser.open", lambda url: True)
    return runtime


def run(desk, *steps):
    return json.loads(desk.run_plan(list(steps)))


def latest(desk):
    return desk.tasks.latest()


def settle(desk, seconds=10):
    end = time.monotonic() + seconds
    while desk.plan_active and time.monotonic() < end:
        time.sleep(.01)
    assert not desk.plan_active


# ── states and the record ─────────────────────────────────────────────────

def test_a_plan_is_a_task_with_an_id_and_a_record_of_what_was_checked(desk):
    result = run(desk, step("Next"), step("Back"))
    assert result["status"] == "completed" and result["completed_steps"] == 2
    [task] = desk.tasks.all()
    assert task.id and result["task_id"] == task.id and task.state is TaskState.COMPLETED
    assert [s.state for s in task.steps] == [StepState.VERIFIED] * 2
    assert all(s.checked_by and s.tries == 1 for s in task.steps)


def test_a_finished_task_cannot_run_again():
    task = Task.new([Step(READ)])
    task.move(TaskState.COMPLETED)
    with pytest.raises(ValueError):
        task.move(TaskState.RUNNING)


def test_the_record_is_kept_and_bounded(tmp_path):
    store = TaskStore(tmp_path / "tasks.json")
    for number in range(TaskStore.KEEP + 5):
        task = Task.new([Step(dict(READ))])
        task.title = f"task {number}"
        store.save(task)
    loaded = store.load()
    assert len(loaded) == TaskStore.KEEP and loaded[0].title == f"task {TaskStore.KEEP + 4}"
    data = json.loads(store.path.read_text(encoding="utf-8"))
    data["broken"] = {"id": "broken"}
    store.path.write_text(json.dumps(data), encoding="utf-8")
    assert len(store.load()) == TaskStore.KEEP  # one bad record does not lose the others


def test_typed_text_addresses_and_keys_are_not_written_to_disk(desk):
    run(desk, typing("my private words", reason="Type my private words", expected_result="my private words"),
        {"type": "OpenURL", "target": "https://example.com/a?session=abc123", "reason": "token=abcdef123456"})
    saved = desk.tasks.store.path.read_text(encoding="utf-8")
    assert "private words" not in saved and "abc123" not in saved and "abcdef123456" not in saved
    assert "Search box" in saved and "example.com/a" in saved


def test_nothing_is_written_unless_the_app_asks_for_a_record(asked):
    assert AgentRuntime().tasks.store is None


def test_the_history_can_be_cleared(desk):
    run(desk, step("Next"))
    desk.local_text("clear task history")
    assert desk.tasks.all() == [] and desk.tasks.store.load() == []


# ── bounded retries ───────────────────────────────────────────────────────

def test_a_control_that_appears_late_is_waited_for_and_clicked_once(desk):
    desk.screen.provider.hidden_for = {"Next": 2}
    assert run(desk, step("Next"))["status"] == "completed"
    assert desk.screen.provider.performed == ["Next"] and latest(desk).steps[0].tries == 3


def test_a_control_that_never_appears_is_tried_three_times(desk):
    assert run(desk, step("Missing"))["status"] == "failed"
    assert desk.screen.provider.looks == 3 and desk.screen.provider.performed == []
    record = latest(desk).steps[0]
    assert record.state is StepState.FAILED and record.tries == 3 and not record.attempted


def test_a_step_that_may_have_happened_is_never_tried_again(desk):
    desk.screen.provider.fail = "Next"
    assert run(desk, step("Next"))["status"] == "failed"
    assert desk.screen.provider.performed == ["Next"] and latest(desk).steps[0].attempted


def test_an_unverified_step_is_not_repeated(desk):
    result = run(desk, step("Next", expected_result="Confirmation page"), step("Back"))
    assert result["status"] == "unverified" and desk.screen.provider.performed == ["Next"]
    task = latest(desk)
    assert task.state is TaskState.FAILED and task.steps[0].state is StepState.UNVERIFIED


def test_a_refused_request_is_not_retried(desk):
    assert run(desk, {"type": "ClickElement", "target": "Next"})["status"] == "failed"  # no expected result
    assert desk.screen.provider.looks == 1


def test_stop_ends_the_retries(desk):
    desk.tasks.WAITS = (5, 5)
    threading.Timer(.2, lambda: desk.control("stop")).start()
    started = time.monotonic()
    assert run(desk, step("Missing"))["status"] == "stopped"
    assert time.monotonic() - started < 4 and latest(desk).state is TaskState.STOPPED


def test_only_reading_is_safe_to_repeat():
    assert not Action.from_dict(step("Next")).is_retry_safe
    assert not Action.from_dict({"type": "OpenApplication", "target": "notepad"}).is_retry_safe
    assert Action.from_dict(READ).is_retry_safe


# ── after a restart ───────────────────────────────────────────────────────

def interrupted(desk, *steps, at=0, owner=None):
    """A task as a process that died would leave it: step number `at` was running."""
    task = Task.new([Step(dict(payload)) for payload in steps])
    task.title = "Task from before"
    for done in task.steps[:at]:
        done.state = StepState.VERIFIED
    task.steps[at].state = StepState.RUNNING
    task.owner = owner or {"pid": 2 ** 22 + 12345, "since": 1.0}  # no such process
    desk.tasks.store.save(task)
    return task


def test_after_a_restart_an_unfinished_task_is_marked_and_nothing_runs(desk):
    interrupted(desk, step("Next"), step("Back"), step("Home"), at=1)
    [found] = recover(desk.tasks.store)
    assert found.state is TaskState.INTERRUPTED
    assert found.steps[1].state is StepState.UNVERIFIED and found.steps[1].attempted
    assert desk.screen.provider.performed == [] and recover(desk.tasks.store) == []


def test_a_task_of_a_running_app_is_left_alone(desk):
    interrupted(desk, step("Next"), owner=this_process())
    assert recover(desk.tasks.store) == []


def test_the_notice_after_a_restart_says_what_can_be_done(desk):
    interrupted(desk, step("Next"), step("Back"), at=1)
    words = pick_up(desk.tasks, desk.tasks.store)
    assert "Task from before" in words and "1 of 2" in words and "resume task" in words
    assert pick_up(desk.tasks, desk.tasks.store) == ""


def test_resume_asks_before_repeating_the_step_that_was_running(desk, asked):
    interrupted(desk, step("Next"), step("Back"), step("Home"), at=1)
    recover(desk.tasks.store)
    reply = desk.local_text("resume task")
    assert "may already have happened" in reply and len(asked) == 1 and desk.screen.provider.performed == []
    allow()
    assert desk.screen.provider.performed == ["Back", "Home"]  # the verified step is not run again
    assert latest(desk).state is TaskState.COMPLETED


def test_a_step_that_only_reads_is_resumed_without_asking(desk, asked):
    interrupted(desk, step("Next"), READ, step("Home"), at=1)
    recover(desk.tasks.store)
    desk.local_text("resume the task")
    settle(desk)
    assert asked == [] and desk.screen.provider.performed == ["Home"]
    assert latest(desk).state is TaskState.COMPLETED


def test_skip_leaves_the_uncertain_step_out_and_says_so(desk, asked):
    interrupted(desk, step("Next"), step("Back"), step("Home"), at=1)
    recover(desk.tasks.store)
    desk.local_text("skip that step")
    settle(desk)
    assert asked == [] and desk.screen.provider.performed == ["Home"]
    task = latest(desk)
    assert task.state is TaskState.COMPLETED and task.steps[1].state is StepState.SKIPPED
    assert "skipped" in desk.local_text("task status")


def test_skipping_withdraws_the_question_about_that_step(desk):
    interrupted(desk, step("Next"), step("Back"), at=0)
    recover(desk.tasks.store)
    desk.local_text("resume task")
    desk.local_text("skip that step")
    settle(desk)
    assert confirm.pending_title() == ""
    allow()
    assert desk.screen.provider.performed == ["Back"]


def test_text_that_was_not_saved_is_not_guessed(desk):
    run(desk, typing("hello", target="Later box"))
    desk.tasks = Orchestrator(desk.tasks.store)  # as after a restart
    reply = desk.local_text("resume task")
    assert "was not saved" in reply and desk.screen.provider.performed == []


def test_typed_text_is_still_there_to_resume_before_a_restart(desk):
    assert run(desk, typing("hello", target="Later box"))["status"] == "failed"
    desk.screen.provider.elements.append(Element("l", "Later box", "Edit", (0, 300, 10, 310)))
    assert json.loads(desk.task_command("resume", wait=True))["status"] == "completed"
    assert desk.screen.provider.typed == "hello"


# ── the user's commands ───────────────────────────────────────────────────

def test_status_cancel_and_then_nothing_to_resume(desk):
    run(desk, step("Missing"))
    status = desk.local_text("task status")
    assert "Missing" in status and "0 of 1" in status
    assert desk.local_text("cancel the task").startswith("Cancelled")
    assert latest(desk).state is TaskState.CANCELLED
    assert "no unfinished task" in desk.local_text("resume task")


def test_a_stopped_plan_resumes_where_it_was(desk, asked):
    desk.listeners.append(lambda event: event.get("step") == 2 and desk.control("stop"))
    assert run(desk, step("Next"), step("Back"))["status"] == "stopped"
    desk.listeners.clear()
    desk.begin_request()
    assert json.loads(desk.task_command("resume", wait=True))["completed_steps"] == 2
    assert desk.screen.provider.performed == ["Next", "Back"] and asked == []


def test_after_stop_nothing_resumes_without_a_new_request(desk):
    run(desk, step("Missing"))
    desk.control("stop")
    desk.screen.provider.elements.append(Element("m", "Missing", "Button", (0, 300, 10, 310)))
    assert json.loads(desk.task_command("resume", wait=True))["status"] == "stopped"
    assert desk.screen.provider.performed == []


def test_the_tool_offers_status_resume_skip_and_cancel(desk, monkeypatch):
    from actions.desktop_agent import TOOL, desktop_agent
    monkeypatch.setitem(desktop_agent.__globals__, "get_runtime", lambda: desk)  # however it was imported
    operations = TOOL["parameters"]["properties"]["operation"]["enum"]
    assert {"task_status", "resume_task", "skip_step", "cancel_task"} <= set(operations)
    run(desk, step("Missing"), step("Home"))
    assert "0 of 2" in desktop_agent({"operation": "task_status"})
    assert "finished_with_skips" in desktop_agent({"operation": "skip_step"})
    assert desk.screen.provider.performed == ["Home"]
    assert "no unfinished task" in desktop_agent({"operation": "cancel_task"})


def test_asking_how_it_is_going_does_not_change_the_task(desk):
    heard = []
    desk.listeners.append(lambda event: "step" in event and heard.append(desk.steer("Task status.")))
    assert run(desk, step("Next"))["status"] == "completed" and heard == [False]


def test_pause_and_continue_are_part_of_the_record(desk):
    seen = []

    def pause_once(event):
        if event.get("step") == 1 and not seen:
            desk.control("pause")
            seen.append(latest(desk).state)
            threading.Timer(.2, lambda: desk.control("continue")).start()
    desk.listeners.append(pause_once)
    assert run(desk, step("Next"))["status"] == "completed"
    assert seen == [TaskState.PAUSED] and latest(desk).state is TaskState.COMPLETED


# ── confirmations ─────────────────────────────────────────────────────────

def test_an_allowed_step_continues_the_same_task(desk, asked):
    result = run(desk, step("Send"), step("Next"))
    assert result["status"] == "confirmation" and latest(desk).state is TaskState.WAITING
    allow()
    task = latest(desk)
    assert task.id == result["task_id"] and task.state is TaskState.COMPLETED
    assert desk.screen.provider.performed == ["Send", "Next"]


def test_a_declined_step_stops_the_task_and_can_be_taken_up_again(desk, asked):
    run(desk, step("Send"), step("Next"))
    confirm.resolve(False)
    task = latest(desk)
    assert task.state is TaskState.STOPPED and task.steps[0].state is StepState.PENDING
    assert desk.screen.provider.performed == []
    assert json.loads(desk.task_command("resume", wait=True))["status"] == "confirmation"  # asked again
    allow()
    assert len(asked) == 2 and desk.screen.provider.performed == ["Send", "Next"]
    assert latest(desk).state is TaskState.COMPLETED


def test_cancelling_withdraws_the_question(desk, asked):
    run(desk, step("Send"), step("Next"))
    desk.local_text("cancel task")
    assert confirm.pending_title() == "" and latest(desk).state is TaskState.CANCELLED
    allow()
    assert desk.screen.provider.performed == []


def test_a_step_that_could_not_ask_is_not_left_waiting(desk, asked):
    confirm.request("other", "Restart the computer", "", lambda: "done")
    result = run(desk, step("Send"))
    assert result["status"] == "stopped" and "already waiting" in result["message"]  # nothing to wait for
    task = latest(desk)
    assert task.state is TaskState.STOPPED and "another question" in task.steps[0].note
    assert confirm.pending_title() == "Restart the computer"  # the other question is left alone


def test_only_plain_values_are_written_down_and_the_reason_is_given(desk):
    from core.orchestration.task_store import storable
    saved, missing = storable({"type": "OpenURL", "target": "https://me:pw@example.com/search?q=private#part",
                               "arguments": {"extra": {"token": "abcdef123456"}, "x": 5}, "reason": ""})
    assert saved["target"] == "https://example.com/search" and saved["arguments"] == {"x": 5}
    assert missing == "a detail of it"
    assert storable({"type": "OpenURL", "target": "https://example.com/?q=1", "arguments": {}})[1] == "the full address"
    assert storable({"type": "OpenURL", "target": "https://example.com/", "arguments": {}})[1] == ""


def test_an_approval_that_beats_a_cancel_is_still_recorded(desk):
    run(desk, step("Send"))
    approved = confirm._pending.run  # as if Allow was clicked just before the cancel
    desk.task_command("cancel")
    approved()
    task = latest(desk)
    assert desk.screen.provider.performed == ["Send"]
    assert task.state is TaskState.CANCELLED and task.steps[0].state is StepState.VERIFIED


def test_typed_task_words_work_through_the_app(desk, monkeypatch):
    from main import AssistantWorkerLive
    monkeypatch.setattr("core.agent_runtime.get_runtime", lambda: desk)
    app = AssistantWorkerLive.__new__(AssistantWorkerLive)
    app.ui, app._asst_name, app._offline_active, app._stopped = Mock(), "Assistant", False, threading.Event()
    desk.screen.provider.hidden_for = {"Back": 100}
    run(desk, step("Next"), step("Back"))
    app._on_text_command("Task status.")
    assert "1 of 2" in app.ui.write_log.call_args.args[0]
    desk.screen.provider.hidden_for = {}
    app._on_text_command("resume task")
    settle(desk)
    assert latest(desk).state is TaskState.COMPLETED
    assert desk.screen.provider.performed == ["Next", "Back"]


# ── what counts as checked ────────────────────────────────────────────────

def test_a_check_that_already_held_is_not_recorded_as_verified(desk):
    result = run(desk, step("Next", expected_result="Back"), step("Home"))  # "Back" is there all along
    assert result["status"] == "completed" and result["completed_steps"] == 2
    assert "could not be checked" in result["message"]
    task = latest(desk)
    assert [s.state for s in task.steps] == [StepState.UNPROVEN, StepState.VERIFIED]
    status = desk.local_text("task status")
    assert "1 of 2 steps verified" in status and "Step 1 ran but could not be checked" in status


def test_one_action_whose_check_already_held_is_reported_as_unconfirmed(desk):
    result = json.loads(desk.run(step("Next", expected_result="Back")))
    assert result["status"] == "completed" and not result["verified"] and "already on screen" in result["message"]
    assert json.loads(desk.run(step("Home")))["verified"]


def test_an_empty_expected_result_proves_nothing(desk):
    action = Action.from_dict({"type": "ClickPoint", "target": "", "arguments": {"x": 1, "y": 1},
                               "verification": "window_title"})
    screen = desk.screen.provider.observe()
    assert not desk.executor.adapter.verify(action, screen, screen, None, "Clicked.")
