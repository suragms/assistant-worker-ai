"""The voice screen: the state of the voice, large, with its controls and what was said."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout

from core import i18n, languages
from widgets import localize
from widgets.app_common import Screen, titled
from widgets.conversation_log import ASSISTANT, YOU
from widgets.horizon import state_words
from widgets.ui_kit import Dropdown, field, label, push
from widgets.voice_orb import VoiceOrbWidget

_NAMES = {"app": "Same as the app", "auto": "Detect automatically", "en": "English", "ml": "മലയാളം"}
LINES = 12


def language_picker(layout, title: str, key: str, changed=lambda: None, hint: str = ""):
    """A dropdown for one of the conversation's language choices."""
    box = Dropdown()
    for value in languages.CHOICES:
        box.addItem(_NAMES[value], value)
    box.setCurrentIndex(languages.CHOICES.index(languages.choice(key)))

    def save(index):
        languages.save(key, box.itemData(index))
        changed()

    box.activated.connect(save)
    return field(layout, title, box, hint)


# What can really be done with Malayalam speech here. Only true claims.
NOTES = ("Gemini Live hears and speaks Malayalam. Offline recognition needs a Whisper model and is less "
         "accurate for Malayalam; the small Vosk model and the Windows offline voices do not support it.",
         "Malayalam text is drawn with the bundled Noto Sans Malayalam font.")


def support_note() -> str:
    return NOTES[0]


class VoiceScreen(Screen):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        stage = QVBoxLayout()
        self.orb = VoiceOrbWidget()
        self.orb.setFixedSize(240, 240)
        stage.addWidget(self.orb, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.state = label("", "title")
        self.state.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.mic = label("", "hint")
        self.mic.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        stage.addWidget(self.state)
        stage.addWidget(self.mic)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.talk = push("Talk", window._on_talk_clicked, "primary")
        self.mute = push("Turn the microphone off", self._mute)
        self.stop = push("Stop", window._agent_controls.stop, "danger")
        for button in (self.talk, self.mute, self.stop):
            buttons.addWidget(button)
        buttons.addStretch()
        stage.addLayout(buttons)
        self.box.addLayout(stage)

        frame, box = titled("Language")
        language_picker(box, "Voice input language", languages.LISTEN, window._language_changed)
        language_picker(box, "Voice output language", languages.SPEAK, window._language_changed)
        note = label(support_note(), "hint")
        note.setWordWrap(True)
        box.addWidget(note)
        box.addWidget(push("Voice options", window._toggle_voice_panel))
        self.box.addWidget(frame)

        frame, box = titled("Transcript")
        self.transcript = QVBoxLayout()
        box.addLayout(self.transcript)
        self.box.addWidget(frame)
        self.box.addStretch()
        window._log.said.connect(lambda *_: self.isVisible() and self.show_transcript())
        self.show_state("IDLE")
        self.show_transcript()

    def _mute(self) -> None:
        self.window_._toggle_mute()
        self.refresh()

    def show_state(self, state: str, words: str = "") -> None:
        self.orb.set_state(state)
        self.state.setText(words or state_words(self.orb._shown_state()))
        muted = self.window_._muted
        self.mic.setText("Microphone off" if muted else "Microphone on")
        self.mute.setText("Turn the microphone on" if muted else "Turn the microphone off")
        self.talk.setText(localize.source(self.window_._talk_btn) if hasattr(self.window_, "_talk_btn") else "Talk")

    def show_transcript(self) -> None:
        said = [(who, text) for who, text, _ in self.window_._log.messages() if who in (YOU, ASSISTANT)]
        while self.transcript.count():
            if widget := self.transcript.takeAt(0).widget():
                widget.hide()
                widget.deleteLater()
        for who, text in said[-LINES:] or [(0, "")]:
            name = {YOU: "You", ASSISTANT: self.window_._assistant_name}.get(who)
            row = label(f"{i18n.translate(name)}: {text}" if name else "Nothing has been said yet.",
                        "" if who == ASSISTANT else "hint")
            row.setWordWrap(True)
            row.setTextFormat(Qt.TextFormat.PlainText)
            if name:
                row.setProperty("i18n_verbatim", True)
            self.transcript.addWidget(row)

    def refresh(self) -> None:
        window = self.window_
        self.show_state(window._assistant_state, localize.source(window._voice_state_label))
        self.show_transcript()
