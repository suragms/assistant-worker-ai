"""The voice pane: how the assistant sounds and how it hears you. The window keeps the behaviour."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QProgressBar, QSlider, QTextEdit, QVBoxLayout, QWidget

from memory.config_manager import AVAILABLE_VOICES, get_tts_speed, get_tts_volume, get_voice
from theme import C
from widgets.icons import IconButton
from widgets.ui_kit import Dropdown, field, label, push, row, sheet

_SPEEDS = ("0.8x", "1.0x", "1.2x", "1.5x")
_KEYS = (("Ctrl+Space", "Talk, or stop"), ("Ctrl+M", "Microphone on or off"), ("Esc", "Stop the assistant"))


def _rule():
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {C.BORDER}; border: none;")
    return line


def build_voice_panel(window) -> QWidget:
    pane = QWidget()
    pane.setObjectName("VoicePanel")
    pane.setMinimumWidth(280)
    pane.setMaximumWidth(380)
    pane.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    pane.setStyleSheet(sheet() + f"""
        QWidget#VoicePanel {{ background: {C.PANEL}; border-left: 1px solid {C.BORDER}; }}
        QProgressBar {{ background: {C.PANEL2}; border: 1px solid {C.BORDER_B}; border-radius: 5px; }}
        QProgressBar::chunk {{ background: {C.PRI}; border-radius: 4px; }}
        QSlider::groove:horizontal {{ height: 4px; background: {C.BORDER_B}; border-radius: 2px; }}
        QSlider::sub-page:horizontal {{ background: {C.PRI}; border-radius: 2px; }}
        QSlider::handle:horizontal {{ background: {C.PRI}; border: 3px solid {C.PANEL};
            width: 14px; height: 14px; margin: -8px 0; border-radius: 10px; }}
        QSlider::handle:horizontal:focus {{ border: 3px solid {C.WHITE}; }}
    """)
    layout = QVBoxLayout(pane)
    layout.setContentsMargins(20, 12, 20, 20)
    layout.setSpacing(8)

    top = QHBoxLayout()
    top.addWidget(label("Voice", "title"))
    top.addStretch()
    close = IconButton("close", "Close", window._toggle_voice_panel, size=28)
    close.quiet = True
    top.addWidget(close)
    layout.addLayout(top)
    window._voice_state_label = label("Ready")
    window._voice_indicator_dot = label("Cloud voice", "hint")
    window._voice_indicator_dot.setWordWrap(True)
    layout.addWidget(window._voice_state_label)
    layout.addWidget(window._voice_indicator_dot)
    window._talk_btn = push("Talk", window._on_talk_clicked, "primary")
    window._talk_btn.setToolTip("Talk or stop (Ctrl+Space)")
    layout.addWidget(window._talk_btn)

    layout.addSpacing(6)
    layout.addWidget(_rule())
    layout.addSpacing(4)
    window._voice_combo = field(layout, "Assistant's voice", Dropdown())
    window._voice_combo.addItems(AVAILABLE_VOICES)
    window._voice_combo.setCurrentText(get_voice())
    window._voice_combo.setToolTip("The assistant reconnects to change its voice.")
    window._voice_combo.currentTextChanged.connect(window._on_voice_combo_changed)
    window._vol_lbl = label(f"Volume: {get_tts_volume()}%")
    window._vol_slider = QSlider(Qt.Orientation.Horizontal)
    window._vol_slider.setRange(0, 100)
    window._vol_slider.setValue(get_tts_volume())
    window._vol_slider.setFixedHeight(28)
    window._vol_slider.setAccessibleName("Volume of the assistant's voice")
    window._vol_slider.valueChanged.connect(window._on_vol_changed)
    layout.addWidget(window._vol_lbl)
    layout.addWidget(window._vol_slider)
    window._test_voice_btn = push("Play a sample", window._on_test_voice_clicked)
    window._test_voice_btn.setToolTip("A stand-in voice reads the sample, so it sounds similar, not identical.")
    window._speed_combo = Dropdown()
    window._speed_combo.addItems(_SPEEDS)
    window._speed_combo.setCurrentText(f"{get_tts_speed():.1f}x")
    window._speed_combo.setAccessibleName("Speed of the sample")
    window._speed_combo.setToolTip("Speed of the sample. In a conversation the voice chooses its own pace.")
    window._speed_combo.currentTextChanged.connect(window._on_speed_changed)
    layout.addLayout(row(window._test_voice_btn, window._speed_combo))

    layout.addSpacing(6)
    layout.addWidget(_rule())
    layout.addSpacing(4)
    window._mic_status_badge = label("Microphone active")
    window._mic_level_pct = label("0%", "hint")
    window._mic_level_pct.setWordWrap(False)
    level = QHBoxLayout()
    level.addWidget(window._mic_status_badge)
    level.addStretch()
    level.addWidget(window._mic_level_pct)
    layout.addLayout(level)
    window._mic_level_bar = QProgressBar()
    window._mic_level_bar.setRange(0, 100)
    window._mic_level_bar.setTextVisible(False)
    window._mic_level_bar.setFixedHeight(10)
    window._mic_level_bar.setAccessibleName("Microphone level")
    layout.addWidget(window._mic_level_bar)
    layout.addWidget(push("Microphone and speakers", window._open_audio_devices))

    layout.addStretch()
    keys = QGridLayout()
    keys.setHorizontalSpacing(14)
    keys.setVerticalSpacing(4)
    keys.setColumnStretch(1, 1)
    for number, (key, meaning) in enumerate(_KEYS):
        for column, text in enumerate((key, meaning)):
            words = label(text, "hint")
            words.setWordWrap(False)
            keys.addWidget(words, number, column)
    layout.addLayout(keys)

    # The conversation shows what is said; other parts of the app still write here.
    window._transcript_area = QTextEdit(pane)
    window._transcript_area.setReadOnly(True)
    window._transcript_area.document().setMaximumBlockCount(200)
    window._transcript_area.hide()
    return pane
