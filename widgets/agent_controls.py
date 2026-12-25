"""The controller behind live control: what is shared, what is being done, and who may say so.

It connects the agent runtime, which works on other threads, with the live bar, the main
window, the overlays and the resource governor.
"""
from __future__ import annotations
import weakref

from PyQt6.QtCore import QObject, QTimer, QSettings, Qt, pyqtSignal, QRunnable, QThreadPool
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import QVBoxLayout, QPushButton, QApplication, QTextEdit
from core import pointer
from core.agent_actions import in_words
from core.agent_runtime import get_runtime
from core.hotkey import PushToTalk, qt_sequence
from core.takeover import InputWatcher
from core.screen_context import ScreenScope
from widgets import motion
from widgets.command_bar import CommandBar
from widgets.icons import PillButton
from widgets.lifetime import when_gone
from widgets.live_bar import LiveBar
from widgets.privacy_dialog import PrivacyDialog
from widgets.question_sheet import LiveSheet
from widgets.share_frame import SCREENS, ShareFrame
from widgets.ui_kit import Dialog, label, sheet
from theme import C, set_theme
from widgets.action_overlay import ActionOverlay
from widgets.agent_pointer import AgentPointer
from widgets.annotation_overlay import MarkBoard

STOP_CHORD = ("ctrl", "alt", "f10")
# Names people use for apps whose program file is called something else.
_APPS = {"msedge": "Edge", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "olk": "Outlook",
         "explorer": "File Explorer", "code": "VS Code", "cmd": "Command Prompt", "ms-teams": "Teams",
         "windowsterminal": "Terminal", "applicationframehost": "this app", "systemsettings": "Settings"}


def app_name(process: str) -> str:
    stem = process[:-4] if process.lower().endswith(".exe") else process
    return _APPS.get(stem.lower()) or (stem.capitalize() if stem.islower() or stem.isupper() else stem)


# The assistant's own window is in front, and it has not seen another one yet.
_NOTHING_YET = {"assistant_foreground", "previous_window_closed", "previous_window_changed"}


def sees(scope, process="") -> str:
    """What is shared, in words."""
    if scope == ScreenScope.OFF.value:
        return "Screen off"
    if scope == ScreenScope.DESKTOP.value:
        return "Sees the whole desktop"
    return f"Sees {app_name(process)}" if process else "Sees the window you use"


def _forget(listeners, listener):
    if listener in listeners:
        listeners.remove(listener)


def button(text, callback, parent=None):
    control = QPushButton(text, parent)
    control.setMinimumHeight(32)
    control.setAccessibleName(text)
    control.setToolTip(text)
    control.clicked.connect(callback)
    return control


class Work(QRunnable):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def run(self):
        self.callback()


class AgentControls(QObject):
    update_received = pyqtSignal(object)
    observed = pyqtSignal(object)
    policy_received = pyqtSignal(object)
    stop_pressed = pyqtSignal()
    task_changed = pyqtSignal(object)  # dict(words, step, total, paused), or None when nothing is being done

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.runtime = get_runtime()
        runtime_ref = self.runtime
        own = weakref.ref(self)

        def pass_on(event):
            controller = own()
            if controller is not None:
                controller.update_received.emit(event)
        self._runtime_listener = pass_on
        self.runtime.listeners.append(pass_on)

        def stop_now():
            """From any thread: end the task at once, then silence the voice on the Qt thread."""
            runtime_ref.control("stop")
            controller = own()
            if controller is not None:
                controller.stop_pressed.emit()
        self.stop_pressed.connect(self.stop)
        self.runtime.watcher = InputWatcher(lambda: runtime_ref.control("pause"), stop_now)
        # Works from any app; Esc twice only counts while the assistant is acting.
        self.stop_key = PushToTalk(lambda held: held and stop_now(), STOP_CHORD)
        if self.stop_key.start() != "global":
            QShortcut(QKeySequence(qt_sequence(STOP_CHORD)), window).activated.connect(self.stop)
        self._unmuted_for_live = False
        self._live_question = None  # what live control means, while that is on screen
        self.update_received.connect(self.receive)
        self.observed.connect(self.receive_context)
        self._busy = self._acting = False
        self._task = None
        self._away = self._orb_out = False  # main window out of sight; the orb stands in for it
        self.orb_when_away = QSettings("AssistantWorker", "DesktopAgent").value("orb_when_away", True, type=bool)
        self._scope = ScreenScope.OFF.value
        self.chip = PillButton(sees(self._scope), self.settings, "screen", "quiet")
        self.live = PillButton("Start live control", self.toggle_live)
        self.resource_words = ""
        self.floating = LiveBar(self, lambda: QSettings("AssistantWorker", "DesktopAgent"))
        self.floating.answered.connect(window._on_confirm_answered)
        self._error_over = QTimer(self)  # a failure is shown for a moment, not until something else happens
        self._error_over.setSingleShot(True)
        self._error_over.setInterval(6000)
        self._error_over.timeout.connect(self._rest)
        self.frame = ShareFrame(window, self.floating)
        self.frame.moved_on.connect(self.observe)
        self.highlight = ActionOverlay()
        self.marks = MarkBoard(window)
        self.pointer = AgentPointer()
        self.command_bar = CommandBar(window)
        window.destroyed.connect(self.command_bar.deleteLater)
        # Keep the controller independent when the main window is minimized,
        # while still releasing both top-level tools with their owning window.
        when_gone(self, _forget, self.runtime.listeners, self._runtime_listener)
        window.destroyed.connect(self.floating.deleteLater)
        window.destroyed.connect(self.highlight.deleteLater)
        window.destroyed.connect(self.pointer.deleteLater)
        self.show_highlights = False
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.observe)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        from core.resource_governor import get_resource_governor
        self.governor = get_resource_governor()
        preferences = QSettings("AssistantWorker", "DesktopAgent")
        try:
            self.governor.set_mode(preferences.value("performance_mode", "AUTO"))
        except ValueError:
            self.governor.set_mode(None)
        self.policy_received.connect(self.apply_policy)
        reference = weakref.ref(self)
        def changed(pressure, policy):
            controller = reference()
            if controller is not None:
                controller.policy_received.emit(policy)
        self._policy_listener = changed
        self.governor.add_listener(self._policy_listener)
        when_gone(self, self.governor.remove_listener, changed)
        self.apply_policy(self.governor.get_effective_policy())
        self.governor.start_monitoring()
        preferences = QSettings("AssistantWorker", "DesktopAgent")
        self.frame.set_wanted(preferences.value("share_frame", True, type=bool))
        self.runtime.stream.enabled = preferences.value("live_screen", False, type=bool)
        self.runtime.executor.adapter.point_clicks = preferences.value("point_clicks", False, type=bool)
        speed = preferences.value("pointer_speed", pointer.DEFAULT)
        self.runtime.executor.adapter.speed = speed if speed in pointer.SPEEDS else pointer.DEFAULT
        for key, attribute in (("excluded_processes", "excluded_processes"), ("excluded_windows", "excluded_windows")):
            value = preferences.value(key)
            if value is not None:
                setattr(self.runtime.screen.policy, attribute, tuple(str(value).splitlines()))
        reduced = preferences.value("reduce_motion", False, type=bool)
        self.runtime.screen.policy.exclude_private = preferences.value("exclude_private", True, type=bool)
        self.wear_theme()
        QGuiApplication.styleHints().colorSchemeChanged.connect(  # later, when Qt has changed the title bars itself
            self.wear_theme, Qt.ConnectionType.QueuedConnection)
        self.set_reduce_motion(reduced)
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    def wear_theme(self):
        """The theme the user chose. "System" goes along when Windows turns light or dark."""
        set_theme(QSettings("AssistantWorker", "DesktopAgent").value("theme", "Dark"))

    def set_reduce_motion(self, enabled):
        """One preference for the orbs, the command bar, the marks and the dialogs."""
        motion.set_reduced(enabled)
        self.window._voice_orb.set_reduce_motion(enabled)
        self.floating.orb.set_reduce_motion(enabled)

    def shutdown(self):
        self.timer.stop()
        self.command_bar.shutdown()
        self.stop_key.stop()
        if self.runtime.watcher:
            self.runtime.watcher.stop()
            self.runtime.watcher = None
        self.governor.remove_listener(self._policy_listener)
        self.governor.stop_monitoring()
        self.runtime.control("stop")
        self.runtime.screen.set_scope(ScreenScope.OFF)
        if self.runtime._events:
            self.runtime._events.stop()
        _forget(self.runtime.listeners, self._runtime_listener)
        self.floating.hide()
        self.frame.follow(None)
        self.highlight.hide()
        self.marks.clear()
        self.pointer.hide()

    def apply_policy(self, policy):
        self.timer.setInterval(policy.observation_interval_ms)
        self.window._log.document().setMaximumBlockCount(policy.history_turns * 3)
        self.resource_words = f"{policy.effective_mode.value.capitalize()}, {policy.pressure.value.lower()} load" + (
            ", on battery" if self.governor._on_battery else "")

    def keyboard(self):
        self.open_window()
        self.window._input.setFocus()

    def open_window(self):
        self.window._restore_from_tray()

    def type_here(self):
        """A line to type in, above the app the user is in."""
        self.command_bar.toggle()

    def show_floating(self):
        self.floating.reveal()

    def set_orb_when_away(self, wanted):
        self.orb_when_away = bool(wanted)
        QSettings("AssistantWorker", "DesktopAgent").setValue("orb_when_away", self.orb_when_away)
        self.show_presence()

    def pause_or_continue(self):
        self.runtime.control("continue" if self._task and self._task["paused"] else "pause")

    def visit(self):
        """Push-to-talk was pressed: the bar comes up and leaves again after the answer."""
        if not self.window.isActiveWindow():
            self.floating.reveal("visit")

    def window_away(self, away):
        """The main window was minimised or closed to the tray, or it came back."""
        self._away = away
        self.show_presence()

    def show_presence(self):
        """While the assistant hears, sees or works, something on screen says so.

        That is the main window, and the orb while the main window is out of sight. The
        user may hide the orb; it comes back only when the assistant wakes up again.
        """
        needed = self._away and self.orb_when_away and (
            self.window.assistant_is_present() or self._task is not None or self._scope != ScreenScope.OFF.value)
        if needed != self._orb_out:
            self._orb_out = needed
            if needed:
                self.floating.reveal("away", small=True)
            else:
                self.floating.leave("away")

    def ask(self, title, detail):
        """A permission question is asked where the user is looking."""
        if self.floating.isVisible() or not self.window.isActiveWindow():
            self.floating.ask(title, detail)

    def answered(self, accepted):
        self.floating.end_question()
        if not accepted:  # the task that asked does not go on, and nothing else will say so
            self._set_task(None)
            self._rest()

    def toggle_live(self):
        if self.runtime.stream.live:
            self.runtime.set_scope(ScreenScope.OFF)
        elif self._live_agreed():
            self.start_live()

    def _live_agreed(self):
        """Whether live control was explained before. If not, it is now, and "Start" goes on from there."""
        if QSettings("AssistantWorker", "DesktopAgent").value("live_control_agreed", False, type=bool):
            return True
        window, question = self.window, self._live_question
        put_away = (window.showMinimized if window.isMinimized() else None) if window.isVisible() else window.hide
        self.open_window()
        if question is None:
            question = self._live_question = LiveSheet(window.centralWidget())

            def over():
                self._live_question = None
                if put_away is not None:  # back to the app the user was in
                    put_away()
            question.closed.connect(over)
            question.agreed.connect(self._agree_to_live)
            question.open()
        return False

    def _agree_to_live(self):
        QSettings("AssistantWorker", "DesktopAgent").setValue("live_control_agreed", True)
        self._live_question.dismiss()
        self.start_live()

    def start_live(self):
        self.runtime.stream.live = True
        self.runtime.set_scope(ScreenScope.WINDOW)
        state = self.window.wake_get_state() if self.window.wake_get_state else {}
        if state.get("enabled") and not state.get("awake"):
            self.window._tap_wake_manual()  # asleep, it would neither hear nor see
        if self.window._muted:
            self._unmuted_for_live = True
            self.window._toggle_mute()

    def _show_live(self):
        live = self.runtime.stream.live
        text = "End live control" if live else "Start live control"
        for control in (self.live, self.floating.live):
            control.setText(text)
            control.setAccessibleName(text)
            control.setToolTip(text)
        if not live and self._unmuted_for_live:
            self._unmuted_for_live = False
            if not self.window._muted:
                self.window._toggle_mute()

    def stop(self):
        self.runtime.control("stop")
        self.window._do_interrupt()

    def observe(self):
        if self._busy or self.runtime.screen.scope == ScreenScope.OFF:
            return
        self._busy = True
        def run():
            try:
                self.observed.emit(self.runtime.screen.observe())
            except Exception as exc:
                self.observed.emit(str(exc))
        self.pool.start(Work(run))

    def receive_context(self, context):
        self._busy = False
        scope = self.runtime.screen.scope
        if scope == ScreenScope.OFF:
            return
        flags = set() if isinstance(context, str) else set(context.privacy_flags)
        if "window_changed" in flags:  # the user went on while it looked: look again
            QTimer.singleShot(200, self.observe)
            return
        window = None
        if isinstance(context, str):
            words, hint = "Cannot see this window", context
        elif flags & _NOTHING_YET:
            words, hint = "Sees the next window you use", "Switch to the app you want help with."
        elif flags:
            words = "Hidden: excluded app" if "excluded_window" in flags else "Cannot see this window"
            hint = "Nothing from this window is read or sent."
        else:
            window = context.window_handle
            words = sees(scope.value, context.active_process)
            hint = f"{context.active_window_title}\nPress to change what the assistant can see."
        self.frame.follow(SCREENS if scope == ScreenScope.DESKTOP else window)
        self._say_sharing(words, hint)

    def _say_sharing(self, words, hint="Press to choose what the assistant can see."):
        self.chip.setText(words)
        self.chip.setAccessibleName(words)
        self.chip.setToolTip(hint)
        self.floating.show_sharing(self._scope, words, self.runtime.stream.live)

    def _scope_changed(self, scope):
        self._scope = scope
        self._say_sharing(sees(scope))
        self._show_live()
        shared = scope != ScreenScope.OFF.value
        self.chip.show_as("screen_on" if shared else "screen", "on" if shared else "quiet")
        self.live.show_as(kind="on" if self.runtime.stream.live else "plain")
        self.frame.follow(SCREENS if scope == ScreenScope.DESKTOP.value else None)
        if scope == ScreenScope.OFF.value:
            self.timer.stop()
            self.floating.leave("sharing")
        else:
            self.floating.reveal("sharing")  # sharing stays visible when the main window is hidden
            self.timer.start()
            self.observe()
        self.show_presence()

    def receive(self, event):
        if "scope" in event:
            self._scope_changed(event["scope"])
        if "context" in event:
            self.receive_context(event["context"])
        if "annotate" in event:
            mark = dict(event["annotate"])
            self.marks.show_marks([mark], mark.pop("seconds", 6))
        if "marks" in event:
            self.marks.show_marks(event["marks"], event.get("seconds", 20), event.get("window"))
        if "pointer" in event:
            self.pointer.travel(**event["pointer"])
        state = event.get("state")
        if state == "Acting" and event.get("action") not in (
                "ReadScreen", "ReadWindow", "FindElement", "WaitForCondition"):
            self.marks.clear()  # the screen is about to change under them
        if state in ("stop", "take over") or event.get("scope") == ScreenScope.OFF.value:
            self.marks.clear()
            self.pointer.hide()
        if event.get("bounds") and self.show_highlights:
            self.highlight.highlight(event["bounds"])
        if "step" in event:
            self._set_task(words=event["reason"], step=event["step"], total=event["total"], paused=False)
        if "plan" in event and event["plan"] != "confirmation":
            self._set_task(None)
            self._rest()
        if state:
            self._state_changed(state, event)

    def _state_changed(self, state, event):
        in_plan = bool(self._task and self._task["total"])
        if state in ("Observing", "Acting", "Verifying"):
            if not in_plan:
                self._set_task(words=event.get("reason") or in_words(event["action"]), step=0, total=0, paused=False)
            self.window._apply_state("THINKING" if state == "Observing" and not in_plan else "ACTING")
        elif state in ("pause", "continue", "resume"):
            if self._task:
                self._set_task(**{**self._task, "paused": state == "pause"})
        elif state in ("stop", "take over"):
            self._set_task(None)
            self._rest()
        elif state in ("failed", "unverified"):
            self._set_task(None)
            self.window._apply_state("ERROR", event.get("message", ""))
            self._error_over.start()
        elif state in ("completed", "stopped", "confirmation") and not in_plan:
            self._set_task(None)
            self._rest()

    def _set_task(self, words=None, step=0, total=0, paused=False):
        self._task = dict(words=words, step=step, total=total, paused=paused) if words else None
        self._warm_frame()
        self.floating.show_task(words or "", step, total, paused)
        self.task_changed.emit(self._task)
        self.show_presence()

    def _warm_frame(self):
        self.frame.act(self._acting and not (self._task and self._task["paused"]))

    def _rest(self):
        """Back to what the voice was doing before."""
        self._error_over.stop()
        if self.window._assistant_state in ("ACTING", "THINKING", "ERROR"):
            self.window._apply_state(self.window._resting_state)

    def voice_state(self, state, words=""):
        if state != "ERROR":
            self._error_over.stop()
        self._acting = state == "ACTING"
        self._warm_frame()
        self.floating.show_state(state, words)
        self.show_presence()

    def settings(self):
        dialog = PrivacyDialog(self, lambda: QSettings("AssistantWorker", "DesktopAgent"))
        dialog.exec()
        dialog.deleteLater()

    def logs(self):
        dialog = Dialog(self.window)
        dialog.setWindowTitle("Developer logs")
        dialog.resize(700, 420)
        dialog.setStyleSheet(sheet() + f"""QTextEdit {{ color: {C.TEXT}; background: {C.PANEL};
            border: 1px solid {C.BORDER}; border-radius: 12px; padding: 8px; font: 9pt "Consolas"; }}""")
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(label("Developer logs", "title"))
        text = QTextEdit()
        text.setReadOnly(True)
        text.setAccessibleName("Developer logs")
        text.setPlainText("\n".join(self.window._log.diagnostics))
        layout.addWidget(text)
        dialog.exec()
