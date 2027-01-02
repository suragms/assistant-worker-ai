"""The gate for every tool the model can call, other than desktop_agent's own.

An operation that is not listed here as safe to run at once is asked about on
screen first, so a new tool or a new operation asks until somebody decides
otherwise. The gate also settles what the operation is, once, and writes it back:
the tool receives exactly what was judged.
"""
import codecs
import contextvars
import hashlib
import io
import json
import os
import threading
import tokenize
import time
from pathlib import Path

from core import confirm, diagnostics, file_safety, observe, window_focus
from core.untrusted import Failed, Refused

# What the user calls the tools they are asked about.
_NAMES = {"file_controller": "Files", "computer_control": "Keyboard and mouse", "browser_control": "Browser",
          "dev_agent": "Write and run code", "send_message": "Send message", "computer_settings": "Computer",
          "code_helper": "Code", "file_processor": "Files", "game_updater": "Games", "open_app": "Open"}

# Everything these offer only reads, searches, shows, plays or notes down. The player opens media only.
_ALWAYS = {"flight_finder", "planner", "reminder", "video_player", "weather_report", "web_search",
           "youtube_video"}

# For these, the operations that run at once. Some still ask: see _reasons_to_ask.
_SAFE = {
    "file_controller": {"list", "find", "largest", "disk_usage", "duplicates", "info", "read",
                        "create_file", "create_folder", "move", "copy", "rename"},
    "computer_control": {"scroll", "move", "wait", "focus_window"},
    "browser_control": {"go_to", "search", "new_tab", "list_browsers", "switch", "scroll", "get_text",
                        "get_url", "back", "forward", "reload", "close_tab", "close", "close_all"},
    "code_helper": {"explain", "write", "build"},  # build asks by itself before it runs what it wrote
    "desktop_control": {"list", "stats", "wallpaper", "wallpaper_url", "windows"},
    "game_updater": {"update", "install", "list", "download_status", "schedule_status", "cancel_schedule"},
    "projects": {"list", "add", "use", "search", "conversations"},
    # Reading and reporting. An export always makes a new file and never replaces one.
    "documents": {"add", "list", "remove", "latest", "read", "search", "ask", "summarize", "compare", "tables",
                  "export_table", "present", "meeting", "meeting_tasks"},  # meeting_tasks asks by itself
    # Web reading only, into a report of its own.
    "research": {"start", "history", "show", "export"},
    "background_tasks": {"status", "result", "cancel", "pause", "resume", "retry", "unfinished"},
    # Writing, running, git changes and undo each ask inside the tool, showing exactly what they will do.
    "coding": {"inspect", "search", "errors", "test", "test_check", "test_gaps", "scan", "dependencies", "task", "git_status", "git_diff", "review", "branch",
               "commit", "push", "pull_request", "undo_change"},
    # Each step an agent takes comes back through this gate on its own.
    "agent_team": {"run", "plan", "list"},
    # A draft is never sent; calendar events are kept on this PC only.
    "email_draft": {"draft", "read"},
    "calendar_events": {"add", "list", "upcoming", "import", "export"},
    # A saved step comes back through this gate when it runs. Deleting one asks.
    "workflows": {"list", "save", "show", "run", "pause", "resume", "history", "notifications", "export"},
}

# computer_settings: what types, sends a key or closes a program asks. Restart,
# shutdown and Wi-Fi ask inside the tool.
SETTINGS_ASK = frozenset({"type_text", "write_on_screen", "type", "write", "press_key", "enter", "paste",
                          "close_app"})
SETTINGS_SAFE = frozenset({
    "volume_up", "volume_down", "volume_set", "mute", "unmute", "toggle_mute", "brightness_up",
    "brightness_down", "sleep_display", "screen_off", "pause_video", "play_pause", "close_window",
    "full_screen", "fullscreen", "minimize", "maximize", "snap_left", "snap_right", "switch_window",
    "show_desktop", "task_manager", "focus_search", "refresh_page", "reload", "reload_n", "refresh_n",
    "reload_page_n", "close_tab", "new_tab", "next_tab", "prev_tab", "go_back", "go_forward", "zoom_in",
    "zoom_out", "zoom_reset", "find_on_page", "scroll_up", "scroll_down", "scroll_top", "scroll_bottom",
    "page_up", "page_down", "copy", "cut", "undo", "redo", "select_all", "save", "escape", "screenshot",
    "lock_screen", "open_settings", "file_explorer", "open_run", "dark_mode"})

_SAFE["personal"] = {"profile", "progress", "week", "goals", "add_goal", "add_milestone", "complete_milestone",
                     "remove_goal", "review_projects", "find_projects", "related", "duplicates", "compare_job",
                     "backup",  # encrypted; export_data is not listed, so the gate asks before writing everything out readable
                     "restore", "delete_data"}  # these two ask on screen themselves, saying what will go
_SAFE["decisions"] = {"analyse", "list", "show", "choose"}
_SAFE["engineering"] = {"health", "analyse_error", "app_log", "history", "improvements", "usage", "tools",
                        "recover", "apply_improvement", "rollback"}  # these three ask on screen themselves
_SAFE["feedback"] = {"record", "list"}  # approving a preference has no tool: only the window does it
_SAFE["productivity"] = {"briefing", "inbox", "meetings", "priorities", "recommend", "deadlines", "follow_ups",
                        "project"}
KNOWN_TOOLS = _ALWAYS | set(_SAFE) | {"computer_settings", "file_processor", "send_message", "dev_agent",
                                      "desktop_agent", "open_app", "services"}

# How much of a program the question shows.
_SHOWN_LINES, _SHOWN_CHARS = 400, 20_000

_BLIND = {"click", "left_click", "double_click", "right_click", "drag", "screen_click", "screen_find"}


_CALL: contextvars.ContextVar = contextvars.ContextVar("tool_call", default=None)
# Seconds a tool that only looks may take before the answer is given up. A change is never cut off.
_LIMITS = {"weather_report": 60, "web_search": 90}
_LIMIT = 300


def time_limit(name, parameters):
    from core.agents import registry
    return _LIMITS.get(name, _LIMIT) if registry.read_only(name, parameters) else None


def _limited(name, parameters, run):
    """`run` with the time limit. A read that overruns is left to end by itself; its answer is dropped."""
    def limited():
        limit = None if name == "desktop_agent" else time_limit(name, parameters)
        if limit is None:
            return run()
        box, context = {}, contextvars.copy_context()

        def work():
            try:
                box["answer"] = context.run(run)
            except BaseException as error:  # handed back to the caller below
                box["error"] = error

        thread = threading.Thread(target=work, daemon=True, name=f"read-{name}")
        thread.start()
        thread.join(limit)
        if thread.is_alive():
            answer = Failed("This took too long, so I stopped waiting for it. Nothing was changed.")
            answer.code = "timeout"
            return answer
        if "error" in box:
            raise box["error"]
        return box["answer"]
    return limited


def _outcome(answer):
    return ("failed", getattr(answer, "code", "")) if isinstance(answer, Failed) else ("done", "")


def guarded_call(name, parameters, run):
    started = time.perf_counter()
    planned, asked_before = observe.planned(), confirm.pending_title()
    token = _CALL.set((name, parameters))
    status, code = "failed", "exception"
    try:
        answer = _guarded(name, parameters, _limited(name, parameters, run))
        status, code = _outcome(answer)
        if confirm.pending_title() not in ("", None, asked_before):
            status = "asked"
        return answer
    finally:
        _CALL.reset(token)
        seconds = time.perf_counter() - started
        diagnostics.record(name, seconds * 1000)
        if not planned:
            observe.direct(name, str(parameters.get("action") or parameters.get("mode") or ""), status, code, seconds)


def _guarded(name, parameters, run):
    from core.agent_runtime import get_runtime
    if name == "desktop_agent":
        return run()  # observes, classifies, asks and verifies by itself
    runtime = get_runtime()
    operation = _settle(name, parameters)
    interactive = name in ("computer_control", "send_message") or (
        name == "browser_control" and operation not in ("go_to", "search", "new_tab", "list_browsers", "switch"))
    context = None
    if interactive:
        if runtime.executor.control.cancelled.is_set():
            return Refused("Automation stopped. A new user request is required.")
        context = runtime.screen.observe(force=True)
        if context.privacy_flags:
            return Refused("Screen context is off or protected. Enable sharing before interacting with "
                           "the current screen.")
    refusal = _refusal(name, operation)
    if refusal:
        return refusal
    if name == "services":
        return _account(operation, parameters, run)
    if name in ("computer_control", "browser_control", "computer_settings") and operation == "screenshot":
        from datetime import datetime
        target = parameters.get("path") or str(Path.home() / "Pictures" / f"AssistantWorker-{datetime.now():%Y%m%d-%H%M%S}.png")
        return runtime.run({"type": "Screenshot", "target": target, "reason": "Save the requested screenshot"})
    reasons = _reasons_to_ask(name, operation, parameters)
    if reasons is None:
        return run()
    program = str(parameters.get("file_path", "")).strip() if (
        operation == "run" and name in ("code_helper", "file_processor")) else ""
    seen = _digest(program) if program else None
    if program:
        reasons = reasons + [_contents(program)]
    if name == "send_message":
        lines = [f"To: {parameters.get('receiver', '')}", f"Platform: {parameters.get('platform', '')}",
                 str(parameters.get("message_text", ""))]
    else:
        lines = reasons + _listing(parameters)

    # computer_settings sends keys to whatever is in front, and screen debugging looks at it;
    # after Allow that is this app.
    refocus = interactive or name == "computer_settings" or operation == "screen_debug"
    window = context.window_handle if interactive else window_focus.target() if refocus else None

    def accepted():
        if runtime.executor.control.cancelled.is_set():
            return Failed("Stopped. Nothing was done.")
        if refocus and not window_focus.restore(window):
            return Failed("The window this was meant for could not be brought back, so nothing was done.")
        if program and _digest(program) != seen:
            return Failed("The file changed after you approved it, so it was not run.")
        if interactive:
            current = runtime.screen.observe(force=True)
            if current.privacy_flags or current.window_handle != context.window_handle or current.fingerprint != context.fingerprint:
                return Failed("The screen changed after approval. Please request the action again.")
        return "Legacy operation attempted; result requires verification. " + str(run())

    title = _NAMES.get(name, name.replace("_", " ").capitalize())
    if operation:
        title += f": {operation.replace('_', ' ')}"
    return _ask("legacy_" + name, title, "\n".join(lines), accepted)


def _account(operation, parameters, run):
    """A connected account: reading runs at once, every change is asked about with what it will really do."""
    from core.integrations import manager
    from core.integrations.base import WRITE, IntegrationError, failed
    found = manager.capability(parameters.get("service"), operation)
    if found is None or found.access != WRITE:
        return run()  # reading, or a name the tool will answer with the ones that exist
    if confirm.pending_title():
        return Refused("A confirmation is already waiting. Allow or cancel it first.")
    try:
        prepared = manager.prepare(parameters.get("service"), operation, parameters)
    except IntegrationError as error:
        return failed(error)

    def accepted():
        from core.agent_runtime import get_runtime
        if get_runtime().executor.control.cancelled.is_set():
            return Failed("Stopped. Nothing was done.")
        try:
            return prepared.perform()
        except IntegrationError as error:
            return failed(error)

    return _ask(f"service_{operation}", prepared.title, "\n".join(prepared.lines), accepted)


def guarded_plugin(name, parameters, run, asks_first=True):
    """Plugins are the user's own code; what the model asks of one is still the user's decision."""
    if not asks_first:
        return run()
    from core.agent_runtime import get_runtime
    runtime = get_runtime()

    def accepted():
        if runtime.executor.control.cancelled.is_set():
            return Failed("Stopped. Nothing was done.")
        return str(run())

    return _ask("plugin_" + name, name.replace("_", " ").capitalize(),
                "\n".join(_listing(parameters)), accepted)


def _settle(name, parameters):
    """The operation as the tool will read it, written back so the two cannot differ."""
    if name == "computer_settings":
        from actions.computer_settings import resolve_action
        parameters["action"], value = resolve_action(parameters)
        if value is not None:
            parameters["value"] = value
    elif name == "code_helper":
        from actions.code_helper import resolve_action
        parameters["action"] = resolve_action(parameters)
    elif name == "open_app":
        parameters["app_name"] = str(parameters.get("app_name") or "").strip()
    elif "action" in parameters:
        parameters["action"] = str(parameters["action"] or "").strip().lower()
    return parameters.get("action", "")


def _refusal(name, operation):
    if name == "computer_control" and operation in _BLIND:
        return Refused("Use desktop_agent to observe and select a structured control before clicking. "
                       "Blind coordinate actions are disabled.")
    if name == "computer_control" and operation in ("random_data", "user_data"):
        return Refused("Use screen_process for privacy-checked screen context. Missing personal information "
                       "must be requested from the user.")
    if name == "desktop_control" and operation not in _SAFE["desktop_control"]:
        return Refused("Use individual desktop_agent file actions with explicit paths; unrestricted generated "
                       "desktop code is disabled.")
    return ""


def _reasons_to_ask(name, operation, parameters):
    """None when it may run at once; otherwise what to add to the question (often nothing)."""
    if name in _ALWAYS:
        return None
    if name == "open_app":
        from actions.open_app import is_app_name
        text = parameters.get("app_name", "")
        return None if not text or is_app_name(text) else ["This is not just the name of an app."]
    if name == "computer_settings":
        from actions import computer_settings
        if operation in SETTINGS_SAFE or operation in computer_settings._IRREVERSIBLE:
            return None
        real = operation in computer_settings.ACTION_MAP or operation in computer_settings._VALUE_ACTIONS
        # A name the tool does not know does nothing: it answers with the names it does know.
        return [] if real or operation in SETTINGS_ASK else None
    if name == "file_processor":
        return _processing(operation, parameters)
    if name == "game_updater":
        from actions.game_updater import wants_shutdown
        return None if (operation or "update") in _SAFE[name] and not wants_shutdown(parameters) else []
    if operation not in _SAFE.get(name, ()):
        if name == "computer_control" and operation == "copy":
            return ["The assistant will read what is on the clipboard, which may be a password."]
        return []
    if name == "workflows" and operation == "save" and parameters.get("every"):
        return ["This will run by itself on a schedule while the app is open."]
    if name == "file_controller" and operation in ("create_file", "move", "copy", "rename"):
        from actions.file_controller import destination_of
        # A rename onto an existing name is refused by the tool itself.
        return _writing(lambda: destination_of(operation, parameters), replaces=operation != "rename")
    if name == "code_helper" and operation in ("write", "build"):
        from actions.code_helper import _resolve_save_path
        return _writing(lambda: _resolve_save_path(str(parameters.get("output_path", "")).strip(),
                                                   str(parameters.get("language", "python")).strip()))
    return None


def _processing(operation, parameters):
    if operation == "run":
        return []
    source = str(parameters.get("file_path", "")).strip()
    if not source:
        return None
    if operation == "extract":
        destination = str(parameters.get("destination") or "")
        return _writing(lambda: Path(destination) if destination else Path(source).parent / Path(source).stem,
                        replaces=False)
    if operation in ("fix", "optimize", "document") and parameters.get("save", True):
        from actions.file_processor import _output_path
        return _writing(lambda: _output_path(Path(source), operation, replace=True))
    return None


def _writing(destination, replaces=True):
    """Creating a file needs a yes when it would replace one, or Windows would run it by itself."""
    try:
        target = destination()
        if target is None:
            return None
        reasons = []
        if replaces and target.is_file():
            reasons.append(f"Replaces the existing file: {target}")
        if file_safety.runs_on_its_own(target):
            reasons.append(f"Windows can run this without asking again: {target}")
        if file_safety.is_secret(target):
            reasons.append(f"This is where keys or passwords are kept: {target}")
        return reasons or None
    except (OSError, ValueError, TypeError) as exc:
        return [f"The destination could not be checked: {exc}"]


def approve_programs(key, title, details, programs, run):
    """Ask before running programs just written: the question shows them, and a change after Allow stops it."""
    from core.agent_runtime import get_runtime
    runtime = get_runtime()
    seen = {path: _digest(path) for path in programs}

    def accepted():
        if runtime.executor.control.cancelled.is_set():
            return Failed("Stopped. Nothing was done.")
        if any(_digest(path) != digest for path, digest in seen.items()):
            return "A file changed after you approved it, so nothing was run."
        return str(run())

    return _ask(key, title, "\n".join([*details, _all_contents(programs)]), accepted)


def _digest(path):
    """What the file holds now; None when it cannot be read."""
    try:
        with open(path, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except (OSError, ValueError):
        return None


def _excerpt(path, chars=_SHOWN_CHARS):
    """The file as it will be read, and whether part is left out; None when it cannot be read."""
    try:
        with open(path, "rb") as stream:
            data = stream.read(_SHOWN_CHARS * 4 + 1)
    except (OSError, ValueError):
        return None, False
    text = data.decode(_encoding(path, data), errors="replace")
    shown = "\n".join(text.splitlines()[:_SHOWN_LINES])[:chars]
    cut = len(data) > _SHOWN_CHARS * 4 or len(shown.rstrip()) < len(text.replace("\r\n", "\n").rstrip())
    return shown, cut


def _contents(path):
    """The program as it will be read, for the question."""
    shown, cut = _excerpt(path)
    if shown is None:
        return "The file could not be read, so there is nothing to show."
    if cut:
        shown += "\n… the rest is not shown here. Open the file to read all of it."
    return f"It will run this file:\n\n{shown}"


def _all_contents(programs):
    """Every program one after the other, within what one question shows."""
    root = os.path.commonpath([str(Path(path).parent) for path in programs])
    parts, left = [], _SHOWN_CHARS
    for number, path in enumerate(programs):
        name = os.path.relpath(path, root).replace(os.sep, "/")
        if left <= 0:
            rest = ", ".join(os.path.relpath(other, root).replace(os.sep, "/") for other in programs[number:])
            parts.append(f"… not shown here, open the folder to read them: {rest}")
            break
        text, cut = _excerpt(path, left)
        if text is None:
            text = "The file could not be read."
        parts.append(f"── {name} ──\n{text}" + ("\n… the rest is not shown here." if cut else ""))
        left -= len(text)
    return "\n\n".join(parts)


def _encoding(path, data):
    """As the interpreter reads it: Python follows a coding line, PowerShell a byte order mark."""
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if str(path).lower().endswith(".py"):
        try:
            return tokenize.detect_encoding(io.BytesIO(data).readline)[0]
        except (SyntaxError, LookupError):
            pass
    return "utf-8-sig"


def _listing(parameters):
    """Everything that will be passed on, one line each."""
    return [f"{key.replace('_', ' ').capitalize()}: "
            f"{value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)}"
            for key, value in parameters.items() if key != "action"]


def _ask(key, title, detail, accepted):
    if confirm.pending_title():
        return Refused("A confirmation is already waiting. Allow or cancel it first.")
    return confirm.request(key, title, detail, _noted(accepted))


def _noted(accepted):
    """What was done after a yes goes in the record too: that is when the change really happens."""
    call, planned = _CALL.get(), observe.planned()
    if call is None or planned:
        return accepted
    name, parameters = call

    def done():
        started, status, code = time.perf_counter(), "failed", "exception"
        try:
            answer = accepted()
            status, code = _outcome(answer)
            return answer
        finally:
            observe.direct(name, str(parameters.get("action") or ""), status, code, time.perf_counter() - started)
    return done
