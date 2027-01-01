"""Small pieces the new screens share, so none of them styles itself."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from theme import C, RADIUS
from widgets.ui_kit import card, label, push, sheet


def screen_sheet() -> str:
    return sheet() + f"""
        QWidget#screen, QWidget#screenBody {{ background: {C.BG}; }}
        QScrollArea {{ background: {C.BG}; border: none; }}
        QFrame#card {{ background: {C.PANEL}; border: 1px solid {C.BORDER}; border-radius: {RADIUS['card']}px; }}
        QListWidget {{ background: transparent; color: {C.TEXT}; border: none; font: 10pt "Segoe UI"; }}
        QListWidget::item {{ padding: 5px 2px; }}
        QTabWidget::pane {{ border: none; }}
        QTabBar::tab {{ color: {C.TEXT_DIM}; background: transparent; padding: 10px 16px; border: none;
            border-bottom: 2px solid transparent; font: 10pt "Segoe UI"; }}
        QTabBar::tab:selected {{ color: {C.WHITE}; border-bottom: 2px solid {C.PRI}; }}
        QTabBar::tab:focus {{ color: {C.PRI}; }}
    """


class Screen(QWidget):
    """A scrolling page with a column of cards."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("screen")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(screen_sheet())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("screenBody")
        self.box = QVBoxLayout(body)
        self.box.setContentsMargins(24, 20, 24, 24)
        self.box.setSpacing(14)
        scroll.setWidget(body)
        outer.addWidget(scroll)

    def refresh(self) -> None:
        pass


def titled(title: str, hint: str = ""):
    """A card; returns (frame, layout)."""
    return card(title, hint)


def actions(*pairs, primary: int = -1) -> QHBoxLayout:
    """A row of buttons from (words, what to do)."""
    line = QHBoxLayout()
    line.setSpacing(8)
    for number, (words, work) in enumerate(pairs):
        line.addWidget(push(words, work, "primary" if number == primary else ""))
    line.addStretch()
    return line


def lines(box: QVBoxLayout, entries: list, empty: str, translated: bool = False) -> None:
    """Replace the labels of `box` with one per entry. Entries are the user's data unless `translated`."""
    while box.count():
        item = box.takeAt(0)
        if widget := item.widget():
            widget.hide()  # deletion waits for the event loop; until then it would show through the new one
            widget.deleteLater()
    for text in entries or [empty]:
        row = label(text, "hint")
        row.setWordWrap(True)
        row.setTextFormat(Qt.TextFormat.PlainText)
        if entries and not translated:
            row.setProperty("i18n_verbatim", True)
        box.addWidget(row)


def rule() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background: {C.BORDER}; border: none;")
    return line
