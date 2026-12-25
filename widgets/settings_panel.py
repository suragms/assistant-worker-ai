"""The menu behind "Settings": the switches, and the way to everything that is set up once."""
from __future__ import annotations

import sys

from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import QVBoxLayout

from core import autostart, wake_word
from core.hotkey import chord_label
from memory.config_manager import get_brief_enabled, get_push_to_talk_enabled, save_brief_enabled
from widgets.sheet import Sheet
from widgets.ui_kit import Switch, label, push


class SettingsPanel(Sheet):
    def __init__(self, window):
        button = window._drawer_btn
        corner = button.mapTo(window.centralWidget(), QPoint(button.width(), button.height() + 4))
        super().__init__(window.centralWidget(), "Settings", width=360,
                         corner=(window.centralWidget().width() - corner.x(), corner.y()))
        self.window_ = window
        controls = window._agent_controls

        self._section("Voice")
        self.wake = self._switch("Wake word", "", window._toggle_wake_word)
        self.nap = push("", window._tap_wake_manual)
        self.body.addWidget(self.nap)
        self.hold = self._switch(
            "Push to talk", f"The microphone is closed until you hold {chord_label()}.", window._toggle_ptt)

        self._section("Start")
        self.start = self._switch("Start with Windows" if sys.platform == "win32" else "Start with the computer", "",
                                  self._start_with_the_computer)
        self.brief = self._switch(
            "Daily briefing", "News and your day, shortly after the start.",
            lambda: save_brief_enabled(self.brief.isChecked()))
        self.orb = self._switch(
            "Orb while this window is out of sight", "It shows that the assistant can hear or see.",
            lambda: controls.set_orb_when_away(self.orb.isChecked()))

        self._section("Set up")
        self._rows(
            ("Name, voice and colour", window._open_customize),
            ("AI provider, screen and privacy", controls.settings),
            ("Microphone and speakers", window._open_audio_devices),
            ("Offline voice and models", window._open_offline_models),
            ("Plugins", window._open_plugin_manager),
            ("Control from your phone", window._open_remote))
        self._section("More")
        self._rows(
            ("Put a shortcut on the desktop", window._create_desktop_shortcut),
            ("Full screen (F11)", window._toggle_fullscreen),
            ("Developer logs", controls.logs))
        self.refresh()

    def _section(self, text):
        self.body.addSpacing(6)
        self.body.addWidget(label(text, "section"))

    def _switch(self, text, hint, changed):
        control = Switch(text, hint)
        control.clicked.connect(lambda _checked=False: changed())
        self.body.addWidget(control)
        return control

    def _rows(self, *rows):
        """Each opens something of its own, so the menu makes room for it."""
        layout = QVBoxLayout()
        layout.setSpacing(0)
        for text, target in rows:
            def go(target=target):
                self.dismiss()
                target()
            layout.addWidget(push(text, go, "row"))
        self.body.addLayout(layout)

    def _start_with_the_computer(self):
        self.window_._set_autostart(self.start.isChecked())
        self.refresh()

    def refresh(self):
        """Show how things are; the wake word changes on other threads."""
        state = self.window_._wake_state()
        phrase = f"Say “{wake_word.WAKE_PHRASE}” to wake the assistant. Until then nothing is sent."
        if self.window_._wake_busy:
            self.wake.set_hint("Downloading what it needs. This happens once.")
        elif not wake_word.can_install():
            self.wake.set_hint("Not part of the installed app. Push to talk works instead.")
        else:
            self.wake.set_hint(phrase if state["ready"] else phrase + " The first time, this downloads what it needs.")
        self.wake.setEnabled(not self.window_._wake_busy and wake_word.can_install())
        self.wake.setChecked(self.window_._wake_busy or state["ready"] and state["enabled"])
        self.nap.setText("Let it sleep now" if state["awake"] else "Wake it up now")
        self.nap.setVisible(state["ready"] and state["enabled"])
        self.hold.setChecked(get_push_to_talk_enabled())
        self.start.setChecked(autostart.is_enabled())
        self.brief.setChecked(bool(get_brief_enabled()))
        self.orb.setChecked(self.window_._agent_controls.orb_when_away)
