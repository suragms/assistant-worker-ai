"""Microphone, speakers, and where the voice comes from."""
from __future__ import annotations

from PyQt6.QtCore import QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout

from core.audio_devices import DEFAULT_LABEL, devices_ready, list_devices
from memory.config_manager import (get_input_device, get_output_device, get_voice_mode, get_wake_threshold,
                                   save_input_device, save_output_device, save_voice_mode, save_wake_threshold)
from widgets.sheet import Sheet
from widgets.ui_kit import Dropdown, field, label, push

_WAKE = ((0.3, "Easily: catches quiet speech, more false alarms"), (0.5, "Normal"),
         (0.7, "Strictly: fewer false alarms, speak clearly"))

_MODES = {
    "automatic": ("Automatic", "Gemini's voice while there is a connection, this PC's own voice without one."),
    "cloud": ("Online only", "Always Gemini's voice. Without a connection there is no answer."),
    "offline": ("Offline only", "Speech is recognised and spoken on this PC."),
}


class AudioSheet(Sheet):
    picked = pyqtSignal()  # something was changed and saved

    def __init__(self, parent, open_models):
        super().__init__(parent, "Microphone and speakers", width=460)
        self.microphone = field(self.body, "Microphone", Dropdown())
        self.body.addSpacing(4)
        self.speakers = field(self.body, "Speakers", Dropdown())
        self._list()
        if not devices_ready():  # they are being looked up on another thread
            timer = QTimer(self)

            def look():
                if devices_ready():
                    timer.stop()
                    self._list()
            timer.timeout.connect(look)
            timer.start(250)
        self.body.addSpacing(4)
        self.mode = Dropdown()
        for key, (name, _hint) in _MODES.items():
            self.mode.addItem(name, key)
        field(self.body, "Voice", self.mode)
        self.mode_hint = label("", "hint")
        self.body.addWidget(self.mode_hint)
        self.mode.currentIndexChanged.connect(self._describe)
        self.mode.setCurrentIndex(self.mode.findData(get_voice_mode()))
        self._describe()
        self.body.addSpacing(4)
        self.wake = Dropdown()
        for value, words in _WAKE:
            self.wake.addItem(words, value)
        stored = get_wake_threshold()
        self.wake.setCurrentIndex(min(range(len(_WAKE)), key=lambda i: abs(_WAKE[i][0] - stored)))
        self._wake_shown = self.wake.currentData()  # a value set by hand is kept unless this is changed
        field(self.body, "“Hey Jarvis” wakes it", self.wake)
        self.body.addSpacing(4)
        models = QHBoxLayout()

        def go():
            self.dismiss()
            open_models()
        models.addWidget(push("Offline voice and models", go))
        models.addStretch()
        self.body.addLayout(models)
        self.primary = push("Save", self._save, "primary")
        self.footer.addStretch()
        self.footer.addWidget(push("Cancel", self.dismiss))
        self.footer.addWidget(self.primary)

    def _list(self):
        for kind, box, saved in (("input", self.microphone, get_input_device()),
                                 ("output", self.speakers, get_output_device())):
            chosen = box.currentData() if box.count() else saved
            box.clear()
            box.addItem(DEFAULT_LABEL, "")
            for name in list_devices(kind, nonblocking=True):
                box.addItem(name, name)
            if chosen and box.findData(chosen) < 0:  # keep the choice while the device is unplugged
                box.addItem(f"{chosen} (not connected)", chosen)
            box.setCurrentIndex(max(0, box.findData(chosen)))

    def _describe(self, *_):
        self.mode_hint.setText(_MODES[self.mode.currentData()][1])

    def _save(self):
        changed = False
        for box, stored, save in ((self.microphone, get_input_device, save_input_device),
                                  (self.speakers, get_output_device, save_output_device),
                                  (self.mode, get_voice_mode, save_voice_mode)):
            if (box.currentData() or "") != stored():
                save(box.currentData() or "")
                changed = True
        if self.wake.currentData() != self._wake_shown:
            save_wake_threshold(self.wake.currentData())
            changed = True
        self.dismiss()
        if changed:  # it reconnects the voice, so only when needed
            self.picked.emit()
