"""The top bar of the main window: who you talk to, where you are, and what applies everywhere."""
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QLabel

from theme import C, DISPLAY_FONT, TEXT_FONT
from widgets.icons import PillButton
from widgets.shell import TopNavigation


class _Header(TopNavigation):
    """In a narrow window the name of who answers gives way, so the buttons keep their words."""

    who = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.make_room()

    def make_room(self):
        if self.who is None:
            return
        self.who.setVisible(True)
        self.who.setVisible(self.row.sizeHint().width() <= self.width())


def build_header(window):
    header = window._header = _Header()
    window._title_lbl = QLabel(window._assistant_name)
    window._title_lbl.setFont(QFont(DISPLAY_FONT, 13, QFont.Weight.Bold))
    window._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
    window._title_lbl.setProperty("i18n_verbatim", True)  # the assistant's own name
    window._provider_btn = header.who = PillButton("", window._open_provider, kind="quiet")  # who answers
    window._connection_lbl = QLabel()  # only says something when the cloud is not there
    window._connection_lbl.setFont(QFont(TEXT_FONT, 10))
    window._connection_lbl.setStyleSheet(f"color: {C.ACC}; background: transparent; padding-left: 8px;")
    window._connection_lbl.hide()
    window._voice_btn = PillButton("Voice", window._toggle_voice_panel, "voice", "quiet")
    window._drawer_btn = PillButton("Settings", window._toggle_settings, "sliders", "quiet")
    header.page.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding-left: 10px;")
    header.arrange(window._title_lbl, window._provider_btn, window._connection_lbl,
                   (window._voice_btn, window._drawer_btn))
    return header
