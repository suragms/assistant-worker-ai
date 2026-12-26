"""Desktop-agent service shared by voice tools and the Qt controller."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import urlparse

from core.agent_actions import Action, ActionExecutor, ActionResult, ActionType, RiskLevel, TaskControl
from core import input_keys, pointer, routines, window_commands
from core.orchestration import DONE, RESUMABLE, Orchestrator, TaskState
from core.screen_stream import ScreenStream
from core.screen_context import ScreenContextEngine, ScreenScope, resolve_reference


def file_digest(path):
    if path.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("Verified file actions currently support files up to 256 MB.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class DesktopAdapter:
    FILES = {"CreateFolder", "CopyFile", "MoveFile", "RenameFile", "DeleteFile"}
    SUPPORTED = FILES | {"ReadScreen", "ReadWindow", "FindElement", "ClickElement", "SelectItem",
                        "SetValue", "TypeText", "Scroll", "CloseApplication", "FocusWindow",
                        "OpenApplication", "OpenURL", "WaitForCondition",
                        "BrowserNavigate", "BrowserClick", "BrowserType", "Screenshot", "ClickPoint",
                        "DoubleClickElement", "RightClickElement", "PressKey", "Hotkey", "Copy", "Paste"}
    # The pointer visibly travels to these controls first.
    POINTED = {"ClickElement", "DoubleClickElement", "RightClickElement", "SelectItem", "SetValue",
               "TypeText", "Paste", "ClickPoint"}
    APPS = {"chrome": ("chrome.exe", "chrome"), "edge": ("msedge.exe", "msedge"),
            "notepad": ("notepad.exe", "notepad"), "calculator": ("calc.exe", "calculator"),
            "vs code": ("code", "code"), "vscode": ("code", "code"),
            "explorer": ("explorer.exe", "explorer"), "settings": ("ms-settings:", "systemsettings"),
            "powershell": ("powershell.exe", "powershell"), "command prompt": ("cmd.exe", "cmd"),
            "windows terminal": ("wt.exe", "windowsterminal")}

    def __init__(self, screen):
        self.screen = screen
        self._copied_from = self._before_paste = None
        self.speed = pointer.DEFAULT
        self.approach = None  # set by the runtime: moves the drawn pointer, returns when it arrived
        self.point_clicks = False  # opt-in: click a point where no control is exposed

    @staticmethod
    def point_on_screen(action, window_handle):
        """Thousandths of the shared window -> physical screen pixels."""
        return DesktopAdapter.window_point(action.arguments.get("x"), action.arguments.get("y"), window_handle)

    @staticmethod
    def window_point(x, y, window_handle):
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1000 for v in (x, y)):
            raise ValueError("Points need x and y between 0 and 1000 within the shared window.")
        from core.windows_context import picture_rect
        left, top, right, bottom = picture_rect(window_handle)
        return (round(left + (right - left - 1) * x / 1000), round(top + (bottom - top - 1) * y / 1000))

    def needs_screen(self, action):
        return action.type.value not in self.FILES

    def identity(self, action, context, element):
        if action.type.value in self.FILES and action.type.value != "CreateFolder":
            path = self.path(action.target)
            stat = path.stat()
            return (str(path), stat.st_size, stat.st_mtime_ns, file_digest(path))
        if action.type.value == "ClickPoint" and context:
            # A moved, resized or retitled window invalidates the approved point.
            return (context.window_handle, context.active_window_title,
                    self.point_on_screen(action, context.window_handle))
        if action.type.value in ("PressKey", "Hotkey"):
            return (context.window_handle, context.active_window_title)
        if action.type.value == "Paste":
            return (context.window_handle, element, input_keys.clipboard_stamp())
        return (context.window_handle, element) if context else None

    def describe(self, action):
        """Extra detail for the confirmation. Shown to the user only, never returned to the AI."""
        if action.type.value != "Paste":
            return ""
        text = input_keys.clipboard_text()
        return f"Clipboard text ({len(text)} characters): {text[:200]}{'…' if len(text) > 200 else ''}"

    @staticmethod
    def path(value):
        if not value or not isinstance(value, str):
            raise ValueError("An explicit local path is required.")
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise ValueError("Use an absolute local path.")
        if str(path).startswith("\\\\"):
            raise ValueError("Network paths are not supported by local file actions.")
        for component in (path, *path.parents):
            if component.is_symlink() or (hasattr(component, "is_junction") and component.is_junction()):
                raise ValueError("Use the real local path; links and junctions are not accepted for file changes.")
        return path.resolve()

    def validate(self, action, context, element):
        kind = action.type.value
        if kind not in self.SUPPORTED:
            raise ValueError(f"{kind} is not yet supported by the verified adapter.")
        if kind in ("ClickElement", "Scroll", "WaitForCondition", "DoubleClickElement", "RightClickElement",
                    "PressKey", "Hotkey") and (
                action.verification not in ("element_present", "element_absent", "window_title")
                or not action.expected_result):
            raise ValueError("Specify the expected visible element or window title before acting.")
        if kind == "ClickPoint":
            if not self.point_clicks:
                raise PermissionError("Point clicking is off. Turn it on in Screen settings.")
            if self.screen.scope != ScreenScope.WINDOW or context.truncated or any(
                    e.password for e in context.visible_elements):
                raise PermissionError("Point clicking needs a shared window with no protected fields.")
            self.point_on_screen(action, context.window_handle)
        if kind in ("PressKey", "Hotkey"):
            input_keys.sequence(kind, action.target_str)
        if kind in ("PressKey", "Hotkey", "Copy") and any(e.password for e in context.visible_elements):
            raise PermissionError("Keys and copying are not used in a window with a protected field.")
        if kind == "Copy" and element is None and context.active_process.lower() in input_keys.TERMINALS:
            raise PermissionError("Copying is not available in a terminal, where Ctrl+C stops the running program.")
        if kind == "Paste":
            if element is None or element.role != "Edit":
                raise ValueError("Name the observed Edit field to paste into.")
            if not input_keys.clipboard_text():
                raise ValueError("The clipboard has no text to paste.")
        if kind in ("TypeText", "SetValue"):
            if element.role != "Edit" or not isinstance(action.arguments.get("text"), str):
                raise ValueError("Typing requires an observed non-password Edit field and text.")
        if kind in self.FILES:
            source = self.path(action.target)
            if kind == "CreateFolder":
                if source.exists():
                    raise FileExistsError("The destination already exists.")
            elif not source.is_file():
                raise ValueError("Only an explicit existing file can be changed; directory batches are not supported.")
            if kind in ("CopyFile", "MoveFile", "RenameFile"):
                destination = self.path(action.arguments.get("destination"))
                if destination.exists() or not destination.parent.is_dir():
                    raise ValueError("The destination must be new and its parent folder must exist.")
        if kind == "OpenApplication" and action.target.lower() not in self.APPS:
            raise ValueError("Application not in the verified adapter registry.")
        if kind == "OpenURL" and urlparse(action.target).scheme not in ("http", "https"):
            raise ValueError("Only HTTP(S) URLs are accepted.")
        if kind == "Screenshot":
            path = self.path(action.target)
            if path.exists() or not path.parent.is_dir() or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
                raise ValueError("Choose a new PNG/JPEG file in an existing local folder.")

    def perform(self, action, context, element):
        kind = action.type.value
        if kind == "Screenshot":
            import io
            from PIL import Image
            capture = self.screen.observe(force=True, screenshot=True)
            if not capture.screenshot or capture.window_handle != context.window_handle:
                raise PermissionError("The shared window changed or its capture is protected.")
            path = self.path(action.target)
            with path.open("xb") as stream:
                Image.open(io.BytesIO(capture.screenshot)).save(stream, format="PNG" if path.suffix.lower() == ".png" else "JPEG")
            return {"path": str(path), "digest": file_digest(path)}
        if self.approach and kind in self.POINTED:
            if element is not None:
                left, top, right, bottom = element.bounds
                self.approach(((left + right) // 2, (top + bottom) // 2), action, context)
            elif kind == "ClickPoint":
                self.approach(self.point_on_screen(action, context.window_handle), action, context)
        if kind == "ClickPoint":
            self.click_at(self.point_on_screen(action, context.window_handle), context.window_handle)
            return "Clicked."
        if kind.startswith("Browser"):
            from core.browser_agent import perform
            return perform(action, context)
        if kind in ("ReadScreen", "ReadWindow"):
            return json.dumps(context.public(), ensure_ascii=False)
        if kind == "FindElement":
            found = resolve_reference(context, action.target)
            return json.dumps({"id": found.id, "name": found.name, "role": found.role})
        if kind == "WaitForCondition":
            return "The requested condition is visible."
        if kind in self.FILES:
            source = self.path(action.target)
            if kind == "CreateFolder":
                source.mkdir()
                return {"path": str(source)}
            if kind == "DeleteFile":
                source.unlink()
                return {"path": str(source)}
            destination = self.path(action.arguments["destination"])
            digest = file_digest(source)
            # Exclusive creation prevents a racing file from being overwritten.
            with source.open("rb") as src, destination.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            if file_digest(destination) != digest:
                raise RuntimeError("The copy could not be verified. The original was kept.")
            if kind in ("MoveFile", "RenameFile"):
                if file_digest(source) != digest:
                    raise RuntimeError("The original changed during the copy; it was kept.")
                source.unlink()
            return {"path": str(destination), "digest": digest}
        if kind == "OpenApplication":
            from actions.open_app import open_app
            open_app(parameters={"app_name": action.target})
            return "Application opened and observed."
        if kind == "OpenURL":
            import webbrowser
            webbrowser.open(action.target)
            return "Browser navigation requested."
        if kind == "Copy":
            stamp = input_keys.clipboard_stamp()
            self.screen.provider.perform(action, context, element)
            self._copied_from = stamp
            return "Copied to the clipboard."
        if kind == "Paste":
            self._before_paste = self.field_value(context.window_handle, element)
        self.screen.provider.perform(action, context, element)
        return "Result verified in the current window."

    @staticmethod
    def click_at(point, window_handle):
        import win32api
        import win32con
        import win32gui
        if win32gui.GetForegroundWindow() != window_handle:
            win32gui.SetForegroundWindow(window_handle)
        under = win32gui.GetAncestor(win32gui.WindowFromPoint(point), win32con.GA_ROOT)
        if win32gui.GetForegroundWindow() != window_handle or under != window_handle:
            raise RuntimeError("Another window covers that point. Nothing was clicked.")
        win32api.SetCursorPos(point)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)

    def field_value(self, window_handle, element):
        """Read the Value pattern locally; values never enter screen-context logs."""
        from core.windows_context import com_thread
        with com_thread():
            from pywinauto import Desktop
            root = Desktop(backend="uia").window(handle=window_handle).wrapper_object()
            for e, control in self.screen.provider.walk(root, time.monotonic() + 1):
                if e.id == element.id and not e.password:
                    return control.iface_value.CurrentValue
        return None

    def verify(self, action, before, after, element, receipt):
        kind = action.type.value
        if kind == "Screenshot":
            path = Path(receipt["path"])
            return path.is_file() and file_digest(path) == receipt["digest"]
        if kind in self.FILES:
            path = Path(receipt["path"])
            if kind == "DeleteFile":
                return not path.exists()
            if kind == "CreateFolder":
                return path.is_dir()
            return path.is_file() and file_digest(path) == receipt["digest"] and (
                kind == "CopyFile" or not self.path(action.target).exists())
        if after is None or after.privacy_flags:
            return False
        if kind.startswith("Browser"):
            return receipt["verified"]
        if kind in ("ReadScreen", "ReadWindow", "FindElement"):
            return before.window_handle == after.window_handle
        if kind == "OpenApplication":
            return self.APPS[action.target.lower()][1] in after.active_process.lower()
        if kind == "OpenURL":
            # Window title alone does not prove navigation to the requested URL.
            return any(e.role == "Edit" and e.name.rstrip("/") == action.target.rstrip("/")
                       for e in after.visible_elements)
        if kind == "CloseApplication":
            import win32gui
            return not win32gui.IsWindow(before.window_handle)
        if kind == "FocusWindow":
            return before.window_handle == after.window_handle
        if kind == "SelectItem":
            return any(e.id == element.id and e.selected for e in after.visible_elements)
        if kind == "Copy":
            return input_keys.clipboard_stamp() != self._copied_from
        if kind in ("SetValue", "TypeText", "Paste"):
            value = self.field_value(after.window_handle, element)
            if kind == "Paste":
                pasted = input_keys.plain(input_keys.clipboard_text())
                return bool(pasted) and value != self._before_paste and pasted in input_keys.plain(value)
            return value == action.arguments["text"]
        return self._shows(action, after)

    # Checked by looking for what was expected. WaitForCondition is left out: waiting for
    # something that is already there is a true answer.
    LOOKED_FOR = {"ClickElement", "ClickPoint", "DoubleClickElement", "RightClickElement", "PressKey",
                  "Hotkey", "Scroll"}

    @staticmethod
    def _shows(action, screen):
        """Whether the screen has what the action was expected to bring about."""
        if not action.expected_result:
            return False
        if action.verification == "window_title":
            return action.expected_result.casefold() in screen.active_window_title.casefold()
        matches = [e for e in screen.visible_elements if e.name.casefold() == action.expected_result.casefold()]
        if action.verification == "element_present":
            return bool(matches)
        if action.verification == "element_absent":
            return not screen.truncated and not matches
        return False

    def held_before(self, action, before):
        """True when what the check looks for was there already, so finding it afterwards shows nothing."""
        return before is not None and action.type.value in self.LOOKED_FOR and self._shows(action, before)


class AgentRuntime:
    def __init__(self):
        from core.task_memory import TaskMemory
        self.memory = TaskMemory()
        self.screen = ScreenContextEngine()
        self.listeners = []
        self.executor = ActionExecutor(self.screen, DesktopAdapter(self.screen), self.emit)
        self.executor.adapter.approach = self._approach
        self._pointer_at = None
        self._redirected = False  # the user gave a new instruction while a task was running
        self._events = None
        self.watcher = None  # InputWatcher, attached by the UI
        self.stream = ScreenStream(self.screen)
        self.plan_active = False
        self.last_steps = []  # last verified task, so it can be saved as a routine
        self.tasks = Orchestrator()  # the app gives it somewhere to keep the record

    def emit(self, event):
        if self.watcher and "state" in event:
            self.watcher.detector.set_acting(event["state"] == "Acting")
        for callback in tuple(self.listeners):
            try:
                callback(event)
            except RuntimeError:
                self.listeners.remove(callback)  # A Qt window was destroyed.
            except Exception:
                import logging
                logging.getLogger("assistant.agent").warning("Activity listener failed; execution policy remains active.")

    def _approach(self, point, action, context):
        """Show where the assistant is going. Stop and Pause still work on the way."""
        if not self.listeners:
            return
        start = self._pointer_at or context.cursor_position or None
        travel = pointer.seconds(start, point, self.executor.adapter.speed)
        if not travel:
            return
        control = self.executor.control
        self.emit({"pointer": {"start": start, "end": point, "seconds": travel}})
        control.cancelled.wait(travel)
        self._pointer_at = point
        control.checkpoint(time.monotonic() + action.timeout)

    def set_scope(self, scope):
        self.screen.set_scope(scope)
        if self.screen.scope != ScreenScope.WINDOW:
            self.stream.live = False
        if self.screen.scope == ScreenScope.OFF:
            self.executor.control.stop()
            if self._events:
                self._events.stop()
                self._events = None
        elif self._events is None:
            from core.windows_context import WindowEvents
            self._events = WindowEvents(self.screen.invalidate)
            self._events.start()
        self.emit({"scope": self.screen.scope.value})

    def control(self, command):
        if command in ("stop", "take over"):
            self._redirected = False
            self.executor.control.stop()
            from core import confirm
            confirm.resolve(False)
        elif command == "pause":
            self.executor.control.pause()
            self.tasks.pause(True)
        elif command in ("continue", "resume"):
            if self.watcher:
                self.watcher.resume()
            self.executor.control.resume()
            self.tasks.pause(False)
        self.emit({"state": command})
        return command.capitalize() + "."

    MAX_PLAN_STEPS = 15
    PAUSE_LIMIT_SECONDS = 300

    def run(self, payload):
        action = Action.from_dict(payload)
        with self._watching():
            result = self.executor.execute(action, on_approved=None)
        if self._take_redirect() and result.status == "stopped":
            result.status, result.message = "redirected", self.REDIRECTED
        self._mark_point(action, result)
        if result.status == "completed":
            self.last_steps = [routines.step_of(action)]
        return json.dumps(asdict_result(result), ensure_ascii=False)

    def run_plan(self, steps, dry_run=False):
        """Run several actions in order, stopping at the first one not verified."""
        if not isinstance(steps, list) or not 1 <= len(steps) <= self.MAX_PLAN_STEPS:
            raise ValueError(f"A plan needs between 1 and {self.MAX_PLAN_STEPS} steps.")
        actions = [Action.from_dict(step) for step in steps]  # reject bad plans before acting
        if dry_run:
            return json.dumps({"status": "dry_run", "steps": [
                {"step": i, "type": a.type.value, "target": a.target_str, "reason": a.reason,
                 "needs_confirmation": a.risk_level >= RiskLevel.HIGH}
                for i, a in enumerate(actions, 1)]}, ensure_ascii=False)
        if self.plan_active:
            return json.dumps({"status": "busy", "message": "A plan is already running."})
        return json.dumps(self._run_steps(self.tasks.begin(actions), 0), ensure_ascii=False)

    def _run_steps(self, task, start):
        control = self.executor.control
        total, status, message = len(task.steps), "completed", ""
        self.plan_active, self.tasks.current = True, task
        try:
            with self._watching():
                for index in range(start, total):
                    if task.steps[index].state in DONE:
                        continue
                    if not self._wait_to_continue(control):
                        status, message = "stopped", "Stopped. No further steps will run."
                        break
                    if self._redirected:
                        break
                    action = task.action(index)
                    if action is None:
                        status, message = "failed", f"Step {index + 1} cannot run again: part of it was not saved."
                        break
                    self.emit({"step": index + 1, "total": total, "reason": action.reason})
                    result = self._run_step(task, index, action, control)
                    self._mark_point(action, result)
                    if result.status != "completed":
                        status, message = result.status, result.message
                        break
        finally:
            self.plan_active, self.tasks.current = False, None
        if self._take_redirect() and task.next_step() < total and status in ("completed", "stopped"):
            status, message = "redirected", self.REDIRECTED
        if status == "completed":
            status, message = self._finished(task)
        self.tasks.end(task, status, message)
        self.emit({"plan": status})  # over, or waiting for an answer
        return {"status": status, "completed_steps": task.done(), "total_steps": total, "message": message,
                "task_id": task.id}

    def _run_step(self, task, index, action, control):
        """Run one step. It is tried again only while nothing has been done, and at most twice more."""
        for attempt in range(self.tasks.TRIES):
            self.tasks.started(task, index)
            result = self.executor.execute(action, on_approved=self._resume_after(task, index, control))
            again = not result.attempted and (result.retryable or result.status == "busy")
            if not again or attempt + 1 == self.tasks.TRIES:
                break
            if control.cancelled.wait(self.tasks.WAITS[attempt]):
                result = ActionResult(action.action_id, "stopped", "Stopped. No further actions will run.")
                break
        self.tasks.finished(task, index, result)
        if result.status == "confirmation" and not self.tasks.question(task, index, action.action_id):
            result = ActionResult(action.action_id, "stopped", result.message)  # nothing to wait for
        return result

    def _finished(self, task):
        """The words for a plan with nothing left to run. One without skips can be saved."""
        if task.skipped():
            return "finished_with_skips", f"Finished. {task.caveats()}"
        actions = [task.action(index) for index in range(len(task.steps))]
        if all(actions):
            self.last_steps = [routines.step_of(a) for a in actions]
        return "completed", f"Finished. {task.caveats()}" if task.caveats() else "Every step was verified."

    REDIRECTED = ("The user gave a new instruction while this was running. The remaining steps were not run. "
                  "Look at the screen again and follow what the user just said.")
    # Said along the way, these do not change the task.
    CARRY_ON = {"ok", "okay", "yes", "yeah", "yep", "good", "great", "nice", "perfect", "right", "thanks",
                "thank you", "go on", "keep going", "go ahead", "mm", "mhm", "hmm", "uh", "um"}

    TASK_PHRASES = {
        **dict.fromkeys(("task status", "what happened to my task", "what happened to the task"), "status"),
        **dict.fromkeys(("resume task", "resume the task", "resume my task", "continue task", "continue the task",
                         "continue my task"), "resume"),
        **dict.fromkeys(("skip that step", "skip this step", "skip the step", "skip step"), "skip"),
        **dict.fromkeys(("cancel task", "cancel the task", "cancel my task"), "cancel"),
        "clear task history": "clear",
    }

    def steer(self, text):
        """New words from the user during a task: finish the current step, then hand back to the AI."""
        if not (self.plan_active or self.executor._lock.locked()):
            return False
        control = self.executor.control
        command = window_commands.normalize(text)
        if command in self.CARRY_ON or self.TASK_PHRASES.get(command) == "status" or control.cancelled.is_set():
            return False
        self._redirected = True
        if not control.resumed.is_set():
            control.stop()  # paused: the step that was waiting must not run after all
        return True

    def _take_redirect(self):
        redirected, self._redirected = self._redirected, False
        if redirected:
            # The new instruction is fresh user input, so the next action may run.
            self.executor.control = TaskControl()
        return redirected

    def _resume_after(self, task, index, control):
        def resume(result):
            if task.state is TaskState.CANCELLED:
                self.tasks.finished(task, index, result)  # allowed just before the cancel: keep what happened
                return
            self.tasks.reopen(task)
            self.tasks.finished(task, index, result)
            if result.status == "completed" and not control.cancelled.is_set():
                if index + 1 < len(task.steps):
                    self._run_steps(task, index + 1)
                    return
                self.tasks.end(task, *self._finished(task))
            else:
                self.tasks.end(task, "stopped" if result.status == "completed" else result.status, result.message)
            self.emit({"plan": result.status})
        return resume

    # ── a plan that did not finish ────────────────────────────────────────
    def task_command(self, what, wait=False):
        """"status", "resume", "skip", "cancel" or "clear". A resumed plan runs here
        when `wait`, else on a thread of its own."""
        from core import confirm
        tasks = self.tasks
        latest = tasks.latest()
        if what == "status":
            return tasks.describe(latest) if latest else "No task has been recorded."
        if what == "clear":
            tasks.clear()
            return "The task history is cleared."
        if what == "cancel":
            return self._cancel_task()
        if latest and latest.state is TaskState.WAITING:
            if what == "resume" and confirm.pending_title():
                return "It is waiting for you to allow the step on screen."
            tasks.withdraw(latest)  # the question goes; the step can be skipped or asked again
        task = tasks.resumable()
        if task is None:
            return "There is no unfinished task."
        if self.plan_active:
            return "A task is already running."
        if what == "skip" and task.next_step() < len(task.steps):
            tasks.skip(task, task.next_step())
        index = task.next_step()
        if index >= len(task.steps):
            tasks.end(task, *self._finished(task))
            return tasks.describe(task)
        return self._take_up(task, index, wait)

    def _take_up(self, task, index, wait):
        step, action = task.steps[index], task.action(index)
        if action is None:
            return (f"Step {index + 1}, {step.label}, cannot run again because {step.missing} was not saved. "
                    "Say 'skip that step', or ask me for it again.")
        if step.attempted and not action.is_retry_safe:
            return self._ask_to_repeat(task, index)
        return self._continue(task, index, wait)

    def _ask_to_repeat(self, task, index):
        from core import confirm
        if confirm.pending_title():
            return "A question is already on the screen. Answer it first."
        step, key = task.steps[index], f"repeat-{task.id}"

        def again():
            self._continue(task, index, wait=True)
            return self.tasks.describe(task)
        reply = confirm.request(key, "Run this step again?",
                                f"{step.label}\nIt may already have happened. Look at the screen first.", again)
        if not confirm.pending_title():
            return reply  # there was no way to ask
        task.question = key
        return (f"Step {index + 1}, {step.label}, may already have happened, so I have asked on screen before "
                "running it again. Say 'skip that step' to go on without it.")

    def _continue(self, task, index, wait):
        if self.plan_active:
            return "A task is already running."
        if task.state not in RESUMABLE or task.next_step() != index:
            return "That task has changed since. Say 'task status' to see where it is."
        self.tasks.reopen(task)
        self.plan_active = True
        if wait:
            return json.dumps(self._run_steps(task, index), ensure_ascii=False)
        threading.Thread(target=self._run_steps, args=(task, index), daemon=True).start()
        return f"Resuming '{task.title}' at step {index + 1} of {len(task.steps)}."

    def _cancel_task(self):
        task = self.tasks.current or self.tasks.unfinished()
        if task is None:
            return "There is no unfinished task."
        running = self.plan_active
        self.tasks.cancel(task)  # first, so that the run ending now leaves it cancelled
        if running:
            self.control("stop")
        self.emit({"plan": "stopped"})
        return f"Cancelled '{task.title}'. {task.verified()} of {len(task.steps)} steps had been verified."

    def _wait_to_continue(self, control):
        deadline = time.monotonic() + self.PAUSE_LIMIT_SECONDS
        while not control.resumed.wait(.05):
            if self._redirected or control.cancelled.is_set() or time.monotonic() >= deadline:
                return False
        return control is self.executor.control and not control.cancelled.is_set()

    @contextmanager
    def _watching(self):
        if self.watcher:
            self.watcher.start()
        try:
            yield
        finally:
            if self.watcher:
                self.watcher.stop()

    def _mark_point(self, action, result):
        """Show where a point click would land while the user decides."""
        if action.type.value != "ClickPoint" or result.status != "confirmation":
            return
        context = self.screen.observe()
        x, y = self.executor.adapter.point_on_screen(action, context.window_handle)
        self.emit({"annotate": {"bounds": (x - 14, y - 14, x + 14, y + 14), "shape": "circle",
                                "caption": "Click here? Confirm on the assistant.", "seconds": 45}})

    def point(self, target, caption="", shape="box"):
        """Show me: mark a control on screen without touching it."""
        context = self.screen.observe(force=True)
        if context.privacy_flags:
            return "Screen context is off or protected. Enable sharing first."
        element = resolve_reference(context, target)
        self.emit({"annotate": {"bounds": element.bounds, "shape": shape, "caption": caption, "seconds": 8}})
        return f"Pointed at {element.name or element.role}. Nothing was clicked."

    SHAPES = ("box", "circle", "arrow", "underline", "text", "draw")
    MAX_MARKS = 8
    MAX_POINTS = 64

    def draw(self, marks, seconds=20):
        """Draw several marks at once: around controls, or anywhere in the shared window."""
        if not isinstance(marks, list) or not 1 <= len(marks) <= self.MAX_MARKS:
            raise ValueError(f"Draw between 1 and {self.MAX_MARKS} marks.")
        context = self.screen.observe(force=True)
        if context.privacy_flags:
            return "Screen context is off or protected. Enable sharing first."
        seconds = max(3, min(120, float(seconds or 20)))
        placed = [self._place(mark, context) for mark in marks]  # all or nothing
        self.emit({"marks": placed, "seconds": seconds, "window": context.window_handle})
        return f"Drew {len(placed)} mark{'s' if len(placed) != 1 else ''} on screen. Nothing was clicked."

    def _place(self, mark, context):
        if not isinstance(mark, dict) or mark.get("shape", "box") not in self.SHAPES:
            raise ValueError("Each mark needs a shape: " + ", ".join(self.SHAPES) + ".")
        shape, caption = mark.get("shape", "box"), str(mark.get("caption") or "")
        if shape == "text" and not caption:
            raise ValueError("A text mark needs a caption.")
        if mark.get("target"):
            if shape == "draw":
                raise ValueError("Drawings use points, not a target.")
            return {"bounds": resolve_reference(context, mark["target"]).bounds, "shape": shape, "caption": caption}
        if self.screen.scope != ScreenScope.WINDOW:
            raise PermissionError("Drawing at a position needs the current window to be shared. Name a control instead.")

        def at(x, y):
            return self.executor.adapter.window_point(x, y, context.window_handle)
        if shape == "draw":
            points = mark.get("points")
            if not isinstance(points, list) or not 2 <= len(points) <= self.MAX_POINTS or not all(
                    isinstance(p, dict) for p in points):
                raise ValueError(f"A drawing needs 2 to {self.MAX_POINTS} points with x and y.")
            points = [at(p.get("x"), p.get("y")) for p in points]
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            return {"bounds": (min(xs), min(ys), max(xs) + 1, max(ys) + 1), "shape": shape,
                    "caption": caption, "points": points}
        left, top = at(mark.get("x"), mark.get("y"))
        right, bottom = at(mark.get("x2", mark["x"]), mark.get("y2", mark["y"]))
        if right < left or bottom < top:
            raise ValueError("x2 and y2 are the bottom right corner of the mark.")
        return {"bounds": (left, top, right + 1, bottom + 1), "shape": shape, "caption": caption}

    def clear_marks(self):
        self.emit({"marks": []})
        return "Cleared the marks on screen."

    def run_routine(self, name):
        steps = routines.get(name)
        if not steps:
            return f"There is no routine called '{name}'. " + routines.describe()
        return self.run_plan(steps)

    def _routine_command(self, command):
        """'save routine x', 'run routine x', 'delete routine x', 'list routines'."""
        if command == "list routines":
            return routines.describe()
        verb, separator, name = command.partition(" routine ")
        if not separator or verb not in ("save", "run", "delete"):
            return ""
        if verb == "save":
            return routines.save(name, self.last_steps)
        if verb == "delete":
            return routines.delete(name)
        if not routines.get(name):
            return f"There is no routine called '{name}'. " + routines.describe()
        # Off this thread: a routine can take a while and may wait on a pause.
        threading.Thread(target=self.run_routine, args=(name,), daemon=True).start()
        return f"Running routine '{name}'."

    def begin_request(self):
        """Only fresh user input may release the stop latch; a model tool cannot."""
        if self.executor._lock.locked():
            return
        if self.plan_active and not self.executor.control.cancelled.is_set():
            return  # "continue" must not replace the plan's pause latch
        self.executor.control = TaskControl()

    def local_text(self, text):
        """Deterministic context references available with and without cloud reasoning."""
        command = window_commands.normalize(text)
        if command in self.TASK_PHRASES:
            return self.task_command(self.TASK_PHRASES[command])
        if self.executor.control.cancelled.is_set():
            return "Automation stopped. A new user request is required."
        if command in ("clear marks", "clear the marks", "clear drawings", "clear the drawings", "clear the screen marks",
                       "erase the drawings"):
            return self.clear_marks()
        reply = self._routine_command(command)
        if reply:
            return reply
        layout = window_commands.layout_for(command)
        if layout:
            return window_commands.arrange(layout)
        self.memory.check()
        if command in ("open downloads", "open documents"):
            folder = Path.home() / ("Downloads" if "downloads" in command else "Documents")
            if not folder.is_dir():
                return "That folder could not be found. Please provide its path."
            self.memory.folder = folder
            self.memory.selected_file = None
            try:
                os.startfile(str(folder))
            except OSError as exc:
                return f"Could not open {folder.name}: {exc}"
            return f"Requested {folder.name}. You can ask me to find the newest PDF."
        if command in ("find the newest pdf", "find newest pdf", "find the pdf"):
            try:
                return "Found " + self.memory.newest().name + "."
            except ValueError as exc:
                return str(exc)
        if command in ("open it", "open the newest one") and self.memory.folder:
            try:
                path = self.memory.newest() if "newest" in command else self.memory.selected_file
                if path is None or not path.is_file():
                    return "Which file should I open?"
                os.startfile(str(path))
                return f"Requested opening {path.name}; the application has not yet been verified."
            except (OSError, ValueError) as exc:
                return str(exc)
        if command == "move this file to documents" and self.memory.selected_file:
            source = self.memory.selected_file
            destination = Path.home() / "Documents" / source.name
            result = self.executor.execute(Action(ActionType.MoveFile, str(source), {"destination": str(destination)}))
            if result.verified:
                self.memory.folder, self.memory.selected_file = destination.parent, destination
                return f"Moved {source.name} to Documents and verified its contents."
            return result.message
        return ""


def asdict_result(result):
    from dataclasses import asdict
    return asdict(result)


_runtime = None
_runtime_lock = threading.Lock()


def get_runtime():
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = AgentRuntime()
        return _runtime
