"""Compact agent activity, visible sharing controls and floating voice controller."""
from __future__ import annotations
from collections import deque
import weakref

from PyQt6.QtCore import Qt, QObject, QTimer, QSettings, pyqtSignal, QPoint, QRunnable, QThreadPool, QRectF
from PyQt6.QtGui import QCursor, QKeySequence, QPainter, QShortcut
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                             QDialog, QApplication, QMessageBox, QTextEdit)
from core import pointer
from core.agent_runtime import get_runtime
from core.hotkey import PushToTalk, qt_sequence
from core.takeover import InputWatcher
from core.screen_context import ScreenScope
from widgets import motion
from widgets.command_bar import CommandBar
from widgets.privacy_dialog import SCOPES, PrivacyDialog
from widgets.ui_kit import label, paint_card, push, sheet
from widgets.voice_orb import VoiceOrbWidget as VoiceSurface
from theme import C, set_theme
from widgets.action_overlay import ActionOverlay
from widgets.agent_pointer import AgentPointer
from widgets.annotation_overlay import MarkBoard

STOP_CHORD = ("ctrl", "alt", "f10")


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


class FloatingVoice(QWidget):
    """Small always-on-top card: the orb, what it is doing, and what is shared."""

    def __init__(self, controller):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.controller = controller
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Assistant Worker voice controller")
        self.setStyleSheet(sheet())
        self._drag = None
        self._fade = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(8)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.orb = VoiceSurface()
        self.orb.setFixedSize(80, 80)
        top.addWidget(self.orb)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addStretch()
        self.label = label("Ready", "title")
        self.label.setMinimumWidth(172)  # room for "Sharing: current window"
        words.addWidget(self.label)
        self.sharing = label(ScreenScope.OFF.value.capitalize(), "hint")
        self.sharing.setWordWrap(False)
        words.addWidget(self.sharing)
        words.addStretch()
        top.addLayout(words, 1)
        # Stop stays reachable in the compact form too.
        top.addWidget(push("Stop", controller.stop, "danger"))
        self.compact = push("Compact", self.collapse)
        top.addWidget(self.compact)
        layout.addLayout(top)
        self.extras = QWidget()
        row = QHBoxLayout(self.extras)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.live = push("Go live", controller.toggle_live)
        row.addWidget(self.live, 1)
        for text, callback in (("Mic", controller.window._toggle_mute), ("Screen", controller.settings),
                               ("Keyboard", controller.keyboard)):
            row.addWidget(push(text, callback), 1)
        layout.addWidget(self.extras)
        self.adjustSize()

    def collapse(self):
        smaller = not self.extras.isHidden()
        self.extras.setVisible(not smaller)
        self.compact.setText("Expand" if smaller else "Compact")
        self.compact.setAccessibleName(self.compact.text())
        self.adjustSize()

    def show_sharing(self, scope):
        """Sharing is always named in words, and stands out while it is on."""
        on = scope != ScreenScope.OFF.value
        self.sharing.setText(f"Sharing: {SCOPES[ScreenScope(scope)][0].lower()}" if on else "Screen off")
        self.sharing.setProperty("role", "live" if on else "hint")
        self.sharing.setStyleSheet(f"color: {C.ACC}; font: 600 9pt 'Segoe UI';" if on else "")

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            paint_card(painter, QRectF(self.rect()).adjusted(8, 7, -8, -9), 18)
        finally:
            painter.end()

    def hideEvent(self, event):
        motion.stop(self._fade)
        self._fade = None
        self.setWindowOpacity(1.0)
        super().hideEvent(event)

    def reveal(self):
        settings = QSettings("AssistantWorker", "DesktopAgent")
        point = settings.value("floating_position", None)
        screen = QApplication.screenAt(point) if isinstance(point, QPoint) else QApplication.screenAt(QCursor.pos())
        screen = screen or QApplication.primaryScreen()
        area = screen.availableGeometry()
        if not isinstance(point, QPoint):
            point = QPoint(area.center().x()-self.width()//2, area.bottom()-self.height()-32)
        self.move(max(area.left(), min(point.x(), area.right()-self.width())),
                  max(area.top(), min(point.y(), area.bottom()-self.height())))
        if self.isVisible():
            return
        self.setWindowOpacity(0.0)
        self.show()
        self._fade = motion.animate(self, 160, self.setWindowOpacity)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event):
        self._drag = None
        QSettings("AssistantWorker", "DesktopAgent").setValue("floating_position", self.pos())

    def closeEvent(self, event):
        self.controller.runtime.set_scope(ScreenScope.OFF)
        super().closeEvent(event)


class AgentControls(QObject):
    update_received = pyqtSignal(object)
    observed = pyqtSignal(object)
    policy_received = pyqtSignal(object)
    stop_pressed = pyqtSignal()

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.runtime = get_runtime()
        self._runtime_listener = self.update_received.emit
        self.runtime.listeners.append(self._runtime_listener)
        runtime_ref = self.runtime
        own = weakref.ref(self)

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
        self.update_received.connect(self.receive)
        self.observed.connect(self.receive_context)
        self._busy = False
        self.history = deque(maxlen=4)
        self.panel = QWidget()
        self.panel.setStyleSheet(sheet())
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(16, 8, 16, 8)
        row = QHBoxLayout()
        self.chip = button("Screen off", self.settings)
        row.addWidget(self.chip)
        row.addStretch()
        self.live = button("Start live control", self.toggle_live)
        row.addWidget(self.live)
        row.addWidget(button("Floating voice", self.show_floating))
        row.addWidget(button("Stop", self.stop))
        layout.addLayout(row)
        self.task_controls = QWidget()
        task_row = QHBoxLayout(self.task_controls)
        task_row.setContentsMargins(0, 0, 0, 0)
        task_row.addWidget(button("Pause", lambda: self.runtime.control("pause")))
        task_row.addWidget(button("Continue", lambda: self.runtime.control("continue")))
        task_row.addWidget(button("Take over", self.stop))
        task_row.addStretch()
        layout.addWidget(self.task_controls)
        self.task_controls.hide()
        self.activity = QLabel("Ready when you are")
        self.activity.setWordWrap(True)
        self.activity.setAccessibleName("Current agent activity")
        layout.addWidget(self.activity)
        self.resource_status = QLabel()
        self.resource_status.setAccessibleName("Performance profile")
        layout.addWidget(self.resource_status)
        self.floating = FloatingVoice(self)
        self.highlight = ActionOverlay()
        self.marks = MarkBoard(window)
        self.pointer = AgentPointer()
        self.command_bar = CommandBar(window)
        window.destroyed.connect(self.command_bar.deleteLater)
        # Keep the controller independent when the main window is minimized,
        # while still releasing both top-level tools with their owning window.
        floating, highlight = self.floating, self.highlight
        runtime, listener = self.runtime, self._runtime_listener
        def detach_listener():
            if listener in runtime.listeners:
                runtime.listeners.remove(listener)
        self.destroyed.connect(detach_listener)
        window.destroyed.connect(floating.deleteLater)
        window.destroyed.connect(highlight.deleteLater)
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
        governor = self.governor
        self.destroyed.connect(lambda: governor.remove_listener(changed))
        self.apply_policy(self.governor.get_effective_policy())
        self.governor.start_monitoring()
        preferences = QSettings("AssistantWorker", "DesktopAgent")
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
        set_theme(preferences.value("theme", "Dark"))
        self.set_reduce_motion(reduced)
        QApplication.instance().aboutToQuit.connect(self.shutdown)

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
        if self._runtime_listener in self.runtime.listeners:
            self.runtime.listeners.remove(self._runtime_listener)
        self.floating.hide()
        self.highlight.hide()
        self.marks.clear()
        self.pointer.hide()

    def apply_policy(self, policy):
        self.timer.setInterval(policy.observation_interval_ms)
        self.window._log.document().setMaximumBlockCount(policy.history_turns * 3)
        text = f"{policy.effective_mode.value.capitalize()} · {policy.pressure.value.capitalize()} resources"
        if self.governor._on_battery:
            text += " · Battery"
        self.resource_status.setText(text)
        self.resource_status.setToolTip("Voice and requested actions stay available. Optional background work is reduced when resources are limited.")

    def keyboard(self):
        self.window.showNormal()
        self.window.activateWindow()
        self.window._input.setFocus()

    def show_floating(self):
        self.floating.reveal()

    def toggle_live(self):
        if self.runtime.stream.live:
            self.runtime.set_scope(ScreenScope.OFF)
        elif self._live_agreed():
            self.start_live()

    def _live_agreed(self):
        """Explained once: this is the one button that shares the screen by itself."""
        stored = QSettings("AssistantWorker", "DesktopAgent")
        if stored.value("live_control_agreed", False, type=bool):
            return True
        box = QMessageBox(self.window)
        box.setWindowTitle("Start live control?")
        box.setText("The assistant will listen, and see the window you are using, until you end live control.")
        box.setInformativeText(
            "What it sees goes to the AI provider you chose. With Gemini that includes about one picture a second. "
            "Password fields and the apps you excluded stay hidden, and risky actions still ask first.\n\n"
            "Stop it at any time: the Stop button, Esc twice while it is acting, or Ctrl+Alt+F10.")
        start = box.addButton("Start", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        agreed = box.clickedButton() is start
        box.deleteLater()
        if agreed:
            stored.setValue("live_control_agreed", True)
        return agreed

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
            control.setText(text if control is self.live else ("End live" if live else "Go live"))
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
        if self.runtime.screen.scope == ScreenScope.OFF:
            return
        if isinstance(context, str):
            self.chip.setText("Context unavailable")
            self.chip.setToolTip(context)
            return
        if context.privacy_flags:
            self.chip.setText("Context protected")
            return
        self.chip.setText(f"{context.active_process} · {context.active_window_title[:40]}")
        self.chip.setToolTip(f"Application: {context.active_process}\nWindow: {context.active_window_title}\nSharing: {context.scope}")

    def receive(self, event):
        if "scope" in event:
            self.chip.setText(event["scope"].capitalize())
            self.floating.show_sharing(event["scope"])
            self._show_live()
            if event["scope"] == ScreenScope.OFF.value:
                self.timer.stop()
            else:
                self.floating.reveal()  # Screen state stays visible when the main window is hidden.
                self.timer.start()
                self.observe()
        if "context" in event:
            self.receive_context(event["context"])
        if "annotate" in event:
            mark = dict(event["annotate"])
            self.marks.show_marks([mark], mark.pop("seconds", 6))
        if "marks" in event:
            self.marks.show_marks(event["marks"], event.get("seconds", 20), event.get("window"))
        if "pointer" in event:
            self.pointer.travel(**event["pointer"])
        if event.get("state") == "Acting" and event.get("action") not in (
                "ReadScreen", "ReadWindow", "FindElement", "WaitForCondition"):
            self.marks.clear()  # the screen is about to change under them
        if event.get("state") in ("stop", "take over") or event.get("scope") == ScreenScope.OFF.value:
            self.marks.clear()
            self.pointer.hide()
        if "step" in event:
            self.task_controls.show()
            self.activity.setText("\n".join(
                [*self.history, f"Step {event['step']} of {event['total']}: {event['reason']}"]))
        if "state" in event:
            state = event["state"]
            text = f"{state.capitalize()} · {event.get('action', '')}"
            self.task_controls.setVisible(self.runtime.plan_active or
                                          state in ("Observing", "Acting", "Verifying", "pause", "confirmation"))
            if state in ("completed", "failed", "stopped", "unverified"):
                self.history.append(text)
                self.activity.setText("\n".join(self.history))
            else:
                self.activity.setText("\n".join([*self.history, text]))
            self.activity.setToolTip(event.get("message", ""))
            if event.get("bounds") and self.show_highlights:
                self.highlight.highlight(event["bounds"])
            if state in ("Acting", "Observing", "Verifying"):
                self.window._apply_state("ACTING" if state == "Acting" else "THINKING")
            elif state in ("completed", "failed", "stopped", "unverified"):
                self.window._apply_state("ERROR" if state in ("failed", "unverified") else "READY")

    def voice_state(self, state):
        self.floating.label.setText(state.capitalize())
        self.floating.orb.set_state(state)

    def settings(self):
        dialog = PrivacyDialog(self, lambda: QSettings("AssistantWorker", "DesktopAgent"))
        dialog.exec()
        dialog.deleteLater()

    def logs(self):
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Developer logs")
        dialog.resize(700, 420)
        layout = QVBoxLayout(dialog)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText("\n".join(self.window._log.diagnostics))
        layout.addWidget(text)
        dialog.exec()
