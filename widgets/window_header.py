"""The top row of the main window: who you talk to, and where everything else is."""
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from theme import C, DISPLAY_FONT, TEXT_FONT
from widgets.icons import PillButton


class _Header(QWidget):
    """In a narrow window the name of who answers gives way, so the buttons keep their words."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.make_room()

    def make_room(self):
        self.who.setVisible(True)
        self.who.setVisible(self.layout().sizeHint().width() <= self.width())


def build_header(window):
    header = window._header = _Header()
    header.setFixedHeight(54)
    layout = QHBoxLayout(header)
    layout.setContentsMargins(24, 10, 14, 6)
    layout.setSpacing(4)
    window._title_lbl = QLabel(window._assistant_name)
    window._title_lbl.setFont(QFont(DISPLAY_FONT, 13, QFont.Weight.DemiBold))
    window._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
    layout.addWidget(window._title_lbl)
    layout.addSpacing(4)
    window._provider_btn = header.who = PillButton("", window._open_provider, kind="quiet")  # who answers
    layout.addWidget(window._provider_btn)
    window._connection_lbl = QLabel()  # only says something when the cloud is not there
    window._connection_lbl.setFont(QFont(TEXT_FONT, 10))
    window._connection_lbl.setStyleSheet(f"color: {C.ACC}; background: transparent; padding-left: 8px;")
    window._connection_lbl.hide()
    layout.addWidget(window._connection_lbl)
    layout.addStretch()
    for text, icon, callback in (("Workspace", "window", window._open_workspace),
                                 ("Planner", "tick_list", window._open_planner),
                                 ("Memory", "bookmark", window._open_memory_panel)):
        layout.addWidget(PillButton(text, callback, icon, "quiet"))
    window._voice_btn = PillButton("Voice", window._toggle_voice_panel, "voice", "quiet")
    window._drawer_btn = PillButton("Settings", window._toggle_settings, "sliders", "quiet")
    layout.addWidget(window._voice_btn)
    layout.addWidget(window._drawer_btn)
    return header
