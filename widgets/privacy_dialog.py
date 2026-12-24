"""Screen sharing, privacy, appearance and performance settings."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from core import pointer
from core.screen_context import ScreenScope
from theme import set_theme
from widgets.ai_provider_dialog import open_ai_provider_dialog
from widgets.ui_kit import Dropdown, Switch, card, field, label, push, row, sheet

SCOPES = {
    ScreenScope.OFF: ("Off", "The assistant cannot see your screen."),
    ScreenScope.WINDOW: ("Current window", "Only the window you are using."),
    ScreenScope.APP: ("Current app", "The app you are using."),
    ScreenScope.DESKTOP: ("Full desktop", "Everything on screen, except what you exclude below."),
}


class PrivacyDialog(QDialog):
    """`controls` is the AgentControls that owns the state; `preferences` opens its QSettings."""

    def __init__(self, controls, preferences):
        super().__init__(controls.window)
        self.controls, self.preferences = controls, preferences
        runtime, policy, stored = controls.runtime, controls.runtime.screen.policy, preferences()
        self.setWindowTitle("Screen & privacy")
        self.setStyleSheet(sheet())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 16)
        outer.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 4)
        layout.setSpacing(12)
        scroll.setWidget(page)
        outer.addWidget(scroll)
        layout.addWidget(label("Screen & privacy", "title"))
        layout.addWidget(label("Screen sharing starts off each session. Screenshots are not saved.", "hint"))

        frame, box = card("Screen sharing")
        self.scope = Dropdown()
        for scope, (name, _hint) in SCOPES.items():
            self.scope.addItem(name, scope.value)
        self.scope.setAccessibleName("Screen sharing scope")
        self.scope_hint = label("", "hint")
        self.scope.currentIndexChanged.connect(self._describe_scope)
        self.scope.setCurrentIndex(self.scope.findData(runtime.screen.scope.value))
        self._describe_scope()
        box.addWidget(self.scope)
        box.addWidget(self.scope_hint)
        self.live = Switch("Send live screen pictures", "During voice sessions, current window only.")
        self.live.setChecked(runtime.stream.enabled)
        box.addWidget(self.live)
        self.frame = Switch("Frame what is shared", "A thin line around the window or screen. Only you see it.")
        self.frame.setChecked(stored.value("share_frame", True, type=bool))
        box.addWidget(self.frame)
        actions = row(push("Stop sharing now", self.stop_sharing, "danger"),
                      push("Clear current context", runtime.screen.clear))
        actions.addStretch()
        box.addLayout(actions)
        layout.addWidget(frame)

        frame, box = card("Never share", "Matched against app and window names. Separate with commas, "
                                         "and check them before you share.")
        self.private = Switch("Exclude private browser windows")
        self.private.setChecked(policy.exclude_private)
        box.addWidget(self.private)
        self.processes = field(box, "Excluded apps", QLineEdit(", ".join(policy.excluded_processes)))
        self.titles = field(box, "Excluded windows", QLineEdit(", ".join(policy.excluded_windows)))
        layout.addWidget(frame)

        frame, box = card("Actions")
        self.highlights = Switch("Show brief action highlights", "Outlines each control as it is used.")
        self.highlights.setChecked(controls.show_highlights)
        box.addWidget(self.highlights)
        self.speed = Dropdown()
        self.speed.addItems(list(pointer.SPEEDS))
        self.speed.setCurrentText(runtime.executor.adapter.speed)
        field(box, "Pointer speed", self.speed, "Slower is easier to follow and to stop. Instant shows no pointer.")
        self.points = Switch("Allow point clicks", "Where an app exposes no controls. Always asks first.")
        self.points.setChecked(runtime.executor.adapter.point_clicks)
        box.addWidget(self.points)
        layout.addWidget(frame)

        frame, box = card("Appearance and performance")
        self.appearance = Dropdown()
        self.appearance.addItems(["Dark", "Light", "System"])
        self.appearance.setCurrentText(stored.value("theme", "Dark"))
        field(box, "Theme", self.appearance)
        self.reduced = Switch("Reduce motion")
        self.reduced.setAccessibleDescription("Shows each state as a still picture.")
        self.reduced.hint = "Shows each state as a still picture."
        self.reduced.setChecked(controls.window._voice_orb._reduce_motion)
        box.addWidget(self.reduced)
        self.performance = Dropdown()
        self.performance.addItems(["AUTO", "ECO", "BALANCED", "PERFORMANCE"])
        self.performance.setCurrentText(stored.value("performance_mode", "AUTO"))
        field(box, "Performance profile", self.performance,
              "Applies immediately. Restart to apply all memory settings.")
        layout.addWidget(frame)

        frame, box = card("AI provider", "Who answers, and which key and model are used.")
        change = row(push("Change provider…", lambda: open_ai_provider_dialog(
            controls.window, getattr(controls.window, "on_ai_provider_changed", None))))
        change.addStretch()
        box.addLayout(change)
        layout.addWidget(frame)

        apply = push("Apply", self.apply, "primary")
        apply.setDefault(True)
        footer = row(push("Cancel", self.reject), apply, stretch_first=True)
        footer.setContentsMargins(24, 0, 24, 0)
        outer.addLayout(footer)
        available = self.screen().availableGeometry().height() if self.screen() else 768
        self.resize(540, min(760, available - 80))

    def _describe_scope(self, *_):
        self.scope_hint.setText(SCOPES[ScreenScope(self.scope.currentData())][1])

    def stop_sharing(self):
        self.controls.runtime.set_scope(ScreenScope.OFF)
        # Without this, a later Apply would switch sharing straight back on.
        self.scope.setCurrentIndex(self.scope.findData(ScreenScope.OFF.value))

    def apply(self):
        controls, runtime = self.controls, self.controls.runtime
        policy = runtime.screen.policy
        policy.excluded_processes = tuple(v.strip() for v in self.processes.text().split(",") if v.strip())
        policy.excluded_windows = tuple(v.strip() for v in self.titles.text().split(",") if v.strip())
        policy.exclude_private = self.private.isChecked()
        controls.show_highlights = self.highlights.isChecked()
        controls.frame.set_wanted(self.frame.isChecked())
        runtime.stream.enabled = self.live.isChecked()
        runtime.executor.adapter.point_clicks = self.points.isChecked()
        runtime.executor.adapter.speed = self.speed.currentText()
        stored = self.preferences()
        for name, value in (("excluded_processes", "\n".join(policy.excluded_processes)),
                            ("excluded_windows", "\n".join(policy.excluded_windows)),
                            ("exclude_private", policy.exclude_private),
                            ("reduce_motion", self.reduced.isChecked()),
                            ("theme", self.appearance.currentText()),
                            ("performance_mode", self.performance.currentText()),
                            ("pointer_speed", self.speed.currentText()),
                            ("live_screen", self.live.isChecked()),
                            ("share_frame", self.frame.isChecked()),
                            ("point_clicks", self.points.isChecked())):
            stored.setValue(name, value)
        controls.governor.set_mode(self.performance.currentText())
        set_theme(self.appearance.currentText())
        controls.set_reduce_motion(self.reduced.isChecked())
        runtime.set_scope(self.scope.currentData())
        self.accept()
