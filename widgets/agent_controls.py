"""Compact agent activity, visible sharing controls and floating voice controller."""
from __future__ import annotations
from collections import deque
import weakref

from PyQt6.QtCore import Qt, QObject, QTimer, QSettings, pyqtSignal, QPoint, QRunnable, QThreadPool
from PyQt6.QtGui import QCursor, QFont
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                             QDialog, QComboBox, QLineEdit, QFormLayout, QCheckBox, QApplication, QTextEdit)
from core.agent_runtime import get_runtime
from core.takeover import InputWatcher
from core.screen_context import ScreenScope
from widgets.ai_provider_dialog import open_ai_provider_dialog
from widgets.command_bar import CommandBar
from widgets.voice_orb import VoiceOrbWidget as VoiceSurface
from theme import C, set_theme
from widgets.action_overlay import ActionOverlay
from widgets.annotation_overlay import AnnotationOverlay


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
    def __init__(self, controller):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.controller = controller
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Assistant Worker voice controller")
        self.setStyleSheet(f"background:{C.PANEL}; color:{C.TEXT}; border-radius:12px;")
        self._drag = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        self.label = QLabel("Assistant Worker · Ready")
        self.label.setFont(QFont("Segoe UI", 11))
        layout.addWidget(self.label)
        self.sharing = QLabel(ScreenScope.OFF.value)
        layout.addWidget(self.sharing)
        self.orb = VoiceSurface()
        self.orb.setFixedSize(80, 80)
        layout.addWidget(self.orb, alignment=Qt.AlignmentFlag.AlignCenter)
        row = QHBoxLayout()
        row.addWidget(button("Mic", controller.window._toggle_mute))
        row.addWidget(button("Screen", controller.settings))
        row.addWidget(button("Keyboard", controller.keyboard))
        row.addWidget(button("Stop", controller.stop))
        row.addWidget(button("Compact", self.collapse))
        layout.addLayout(row)
        self.adjustSize()

    def collapse(self):
        self.orb.setVisible(not self.orb.isVisible())
        self.adjustSize()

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
        self.show()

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

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.runtime = get_runtime()
        self._runtime_listener = self.update_received.emit
        self.runtime.listeners.append(self._runtime_listener)
        runtime_ref = self.runtime
        self.runtime.watcher = InputWatcher(lambda: runtime_ref.control("pause"),
                                            lambda: runtime_ref.control("stop"))
        self.update_received.connect(self.receive)
        self.observed.connect(self.receive_context)
        self._busy = False
        self.history = deque(maxlen=4)
        self.panel = QWidget()
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(16, 8, 16, 8)
        row = QHBoxLayout()
        self.chip = button("Screen off", self.settings)
        row.addWidget(self.chip)
        row.addStretch()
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
        self.marks = AnnotationOverlay()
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
        window.destroyed.connect(self.marks.deleteLater)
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
        for key, attribute in (("excluded_processes", "excluded_processes"), ("excluded_windows", "excluded_windows")):
            value = preferences.value(key)
            if value is not None:
                setattr(self.runtime.screen.policy, attribute, tuple(str(value).splitlines()))
        reduced = preferences.value("reduce_motion", False, type=bool)
        self.runtime.screen.policy.exclude_private = preferences.value("exclude_private", True, type=bool)
        set_theme(preferences.value("theme", "Dark"))
        window._voice_orb.set_reduce_motion(reduced)
        self.floating.orb.set_reduce_motion(reduced)
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    def shutdown(self):
        self.timer.stop()
        self.command_bar.shutdown()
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
        self.marks.hide()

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
            self.floating.sharing.setText(event["scope"])
            if event["scope"] == ScreenScope.OFF.value:
                self.timer.stop()
            else:
                self.floating.reveal()  # Screen state stays visible when the main window is hidden.
                self.timer.start()
                self.observe()
        if "context" in event:
            self.receive_context(event["context"])
        if "annotate" in event:
            self.marks.annotate(**event["annotate"])
        if event.get("state") in ("stop", "take over") or event.get("scope") == ScreenScope.OFF.value:
            self.marks.clear()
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
        self.floating.label.setText(f"Assistant Worker · {state.capitalize()}")
        self.floating.orb.set_state(state)

    def settings(self):
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Screen & privacy")
        dialog.setMinimumWidth(460)
        layout = QFormLayout(dialog)
        scope = QComboBox()
        scope.addItems([s.value for s in ScreenScope])
        scope.setCurrentText(self.runtime.screen.scope.value)
        scope.setAccessibleName("Screen sharing scope")
        layout.addRow("Sharing", scope)
        policy = self.runtime.screen.policy
        processes = QLineEdit(", ".join(policy.excluded_processes))
        titles = QLineEdit(", ".join(policy.excluded_windows))
        layout.addRow("Excluded apps (patterns)", processes)
        layout.addRow("Excluded windows", titles)
        private = QCheckBox("Exclude private browser windows")
        private.setChecked(policy.exclude_private)
        layout.addRow(private)
        reduced = QCheckBox("Reduce motion")
        reduced.setChecked(self.window._voice_orb._reduce_motion)
        layout.addRow(reduced)
        appearance = QComboBox()
        appearance.addItems(["Dark", "Light", "System"])
        appearance.setCurrentText(QSettings("AssistantWorker", "DesktopAgent").value("theme", "Dark"))
        layout.addRow("Appearance", appearance)
        performance = QComboBox()
        performance.addItems(["AUTO", "ECO", "BALANCED", "PERFORMANCE"])
        performance.setCurrentText(QSettings("AssistantWorker", "DesktopAgent").value("performance_mode", "AUTO"))
        layout.addRow("Performance profile", performance)
        layout.addRow(QLabel("Profile changes apply immediately. Restart to apply all memory settings."))
        highlights = QCheckBox("Show brief action highlights")
        highlights.setChecked(self.show_highlights)
        layout.addRow(highlights)
        live = QCheckBox("Send live screen pictures during voice sessions (current window only)")
        live.setChecked(self.runtime.stream.enabled)
        layout.addRow(live)
        points = QCheckBox("Allow point clicks where an app exposes no controls (always asks first)")
        points.setChecked(self.runtime.executor.adapter.point_clicks)
        layout.addRow(points)
        layout.addRow(QLabel("Screen sharing starts off each session. Screenshots are not saved.\nExclusions use window titles/process names; review before sharing."))
        layout.addRow(button("AI provider…", lambda: open_ai_provider_dialog(
            self.window, getattr(self.window, "on_ai_provider_changed", None))))
        layout.addRow(button("Clear current context", self.runtime.screen.clear))
        layout.addRow(button("Stop sharing", lambda: self.runtime.set_scope(ScreenScope.OFF)))
        def save():
            policy.excluded_processes = tuple(v.strip() for v in processes.text().split(",") if v.strip())
            policy.excluded_windows = tuple(v.strip() for v in titles.text().split(",") if v.strip())
            policy.exclude_private = private.isChecked()
            settings = QSettings("AssistantWorker", "DesktopAgent")
            settings.setValue("excluded_processes", "\n".join(policy.excluded_processes))
            settings.setValue("excluded_windows", "\n".join(policy.excluded_windows))
            settings.setValue("reduce_motion", reduced.isChecked())
            settings.setValue("exclude_private", private.isChecked())
            settings.setValue("theme", appearance.currentText())
            settings.setValue("performance_mode", performance.currentText())
            self.governor.set_mode(performance.currentText())
            set_theme(appearance.currentText())
            self.window._voice_orb.set_reduce_motion(reduced.isChecked())
            self.floating.orb.set_reduce_motion(reduced.isChecked())
            self.show_highlights = highlights.isChecked()
            self.runtime.stream.enabled = live.isChecked()
            self.runtime.executor.adapter.point_clicks = points.isChecked()
            settings.setValue("live_screen", live.isChecked())
            settings.setValue("point_clicks", points.isChecked())
            self.runtime.set_scope(scope.currentText())
            dialog.accept()
        layout.addRow(button("Apply", save))
        dialog.exec()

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
