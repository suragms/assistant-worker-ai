"""Pick the AI provider, its model and key."""
from __future__ import annotations

import threading

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIntValidator, QPainter, QPen
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QLineEdit, QRadioButton, QStackedWidget,
                             QVBoxLayout, QWidget)

from core.providers import NAMES, current_provider, ollama_allowed
from memory.config_manager import load_api_keys, save_ai_settings
from core import i18n
from theme import C
from widgets.ui_kit import Dialog, Dropdown, field, ink_on, label, push, row, sealed, sheet

# provider: (what to expect, key setting or "", [(label, setting, placeholder)])
PROVIDERS = {
    "gemini": ("Real-time voice.", "gemini_api_key", []),
    "openai": ("Speech is recognised on this PC, then sent as text. Slower replies.", "openai_api_key",
               [("Model", "openai_model", "model name from your account"),
                ("Server", "openai_url", "https://api.openai.com")]),
    "claude": ("Speech is recognised on this PC, then sent as text. Slower replies.", "anthropic_api_key",
               [("Model", "claude_model", "claude-opus-5-6")]),
    "ollama": ("Runs on this PC or your own server. No key needed.", "",
               [("Model", "ollama_model", "model you have pulled"),
                ("Server", "ollama_url", "http://localhost:11434")]),
}


class ProviderRow(QRadioButton):
    """A radio button drawn as a full-width row with a description and key status."""

    def __init__(self, name, hint, status):
        super().__init__(name)
        self.hint, self.status = hint, status
        self.setAccessibleDescription(f"{hint} {status}".strip())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(54)

    def sizeHint(self):
        return QSize(440, 54)

    def hitButton(self, _point):
        return True

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            area = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
            chosen = self.isChecked()
            painter.setPen(QPen(QColor(C.PRI if chosen or self.hasFocus() else C.BORDER),
                                2 if self.hasFocus() else 1.2))
            painter.setBrush(QColor(C.PRI_GHO if chosen else C.PANEL2 if self.underMouse() else C.PANEL))
            painter.drawRoundedRect(area, 10, 10)
            dot = QPointF(area.left() + 22, area.center().y())
            painter.setPen(QPen(QColor(C.PRI if chosen else C.TEXT_DIM), 1.5))
            painter.setBrush(QColor(C.PRI) if chosen else Qt.BrushStyle.NoBrush)
            painter.drawEllipse(dot, 8, 8)
            if chosen:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(ink_on(C.PRI)))
                painter.drawEllipse(dot, 3, 3)
            text = area.adjusted(44, 9, -14, -9)
            painter.setFont(QFont("Segoe UI", 9))
            painter.setPen(QColor(C.TEXT_DIM))
            painter.drawText(text, Qt.AlignmentFlag.AlignBottom, i18n.tr(self.hint))
            painter.setPen(QColor(C.GREEN if self.status == "Key saved" else C.TEXT_DIM))
            painter.drawText(text, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, i18n.tr(self.status))
            font = QFont("Segoe UI", 10)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(QColor(C.TEXT))
            painter.drawText(text, Qt.AlignmentFlag.AlignTop, self.text())
        finally:
            painter.end()


class ProviderDialog(Dialog):
    tested = pyqtSignal(bool, str)  # from the thread that tried the connection

    def __init__(self, parent=None, on_change=None):
        super().__init__(parent)
        self.on_change = on_change
        config = load_api_keys()
        self.has_gemini = bool(config.get("gemini_api_key")) or config.get("voice_mode") == "offline"
        self.setWindowTitle("AI provider")
        self.setStyleSheet(sheet())
        layout = self.add_page(spacing=8)
        layout.addWidget(label("AI provider", "title"))
        layout.addWidget(label("Choose who answers. A shared screen picture is sent only if you "
                               "turned live screen pictures on.", "hint"))
        layout.addSpacing(4)

        self.fields, self.rows = {}, {}
        self.group, self.pages = QButtonGroup(self), QStackedWidget()
        for number, (key, name) in enumerate(NAMES.items()):
            hint, secret, settings = PROVIDERS[key]
            saved = bool(config.get(secret)) if secret else False
            option = ProviderRow(name, hint, ("Key saved" if saved else "No key yet") if secret else "")
            self.rows[key] = option
            self.group.addButton(option, number)
            layout.addWidget(option)
            self.pages.addWidget(self._page(config, key, secret, saved, settings))
        self.group.idToggled.connect(self._choose)
        layout.addSpacing(4)
        layout.addWidget(self.pages)
        self.second = Dropdown()
        self.second.addItem("No one", "")
        for key, name in NAMES.items():
            self.second.addItem(name, key)
        self.second.setCurrentIndex(max(0, self.second.findData(config.get("ai_fallback_provider", ""))))
        field(layout, "For documents and research, if it cannot be reached, ask", self.second)
        layout.addWidget(label("That work, with what it reads, is then sent to the second service.", "hint"))
        limit = QLineEdit(str(config.get("ai_daily_limit", "")))
        limit.setPlaceholderText("No limit")
        limit.setValidator(QIntValidator(0, 100000, limit))
        self.limit = field(layout, "Most requests a day to one service (live voice is not counted)", limit)
        layout.addStretch()
        self.error, self.note = label("", "error"), label("", "hint")
        self.error.hide()
        self.note.hide()
        self.add_footer(row(self.error, self.note))  # beside the buttons, where it is seen without scrolling
        save = push("Save", self.save, "primary")
        save.setDefault(True)
        self.checker = push("Test connection", self.test)
        self.tested.connect(self._tested)
        self.buttons = row(self.checker, push("Cancel", self.reject), save)
        self.buttons.insertStretch(1)
        self.add_footer(self.buttons)
        chosen = self.rows[current_provider(config)]
        chosen.setChecked(True)
        chosen.setFocus()

    def _page(self, config, key, secret, saved, settings):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        if secret:
            editor = QLineEdit()
            editor.setPlaceholderText("Saved. Leave empty to keep it" if saved else "Paste your key")
            layout.addWidget(label("API key"))
            editor.setAccessibleName(f"{NAMES[key]} API key")
            layout.addLayout(sealed(editor))
            layout.addSpacing(6)
            self.fields[secret] = editor
        if key == "gemini" and config.get("voice_mode") == "offline":
            layout.addWidget(label("The voice is set to offline only. You can change that under "
                                   "Microphone and speakers.", "hint"))
        for caption, name, placeholder in settings:
            editor = QLineEdit(str(config.get(name, "")))
            editor.setPlaceholderText(placeholder)
            self.fields[name] = field(layout, caption, editor)
            layout.addSpacing(6)
        layout.addStretch()
        return page

    def showEvent(self, event):
        # Real field heights are known only once the style sheet has been applied.
        for child in self.findChildren(QWidget):
            child.ensurePolished()
        self.pages.setMinimumHeight(max(self.pages.widget(number).sizeHint().height()
                                        for number in range(self.pages.count())))
        self._fit()
        super().showEvent(event)

    def _fit(self):
        said = sum(words.heightForWidth(452) + 14 for words in (self.note, self.error) if not words.isHidden())
        self.fit(500, self.page.heightForWidth(500) + 28 + self.buttons.sizeHint().height() + said)

    def _choose(self, number, on):
        if on:
            self.pages.setCurrentIndex(number)
            self._say()

    def provider(self):
        return list(NAMES)[self.group.checkedId()]

    def _say(self, note="", error=""):
        for widget, words in ((self.note, note), (self.error, error)):
            widget.setText(words)
            widget.setVisible(bool(words))
        if self.isVisible():
            self._fit()

    def _fail(self, message):
        self._say(error=message)

    def _values(self):
        """What is typed in, without the keys that were left empty (the stored ones stay)."""
        values = {name: edit.text().strip() for name, edit in self.fields.items()}
        values["ai_provider"] = self.provider()
        values["ai_fallback_provider"] = self.second.currentData()
        values["ai_daily_limit"] = self.limit.text().strip()
        for name in ("gemini_api_key", "openai_api_key", "anthropic_api_key"):
            if not values[name]:
                del values[name]
        return values

    def test(self):
        """Tries the key and model as typed, before anything is saved."""
        from core.providers import health
        config = {**load_api_keys(), **self._values()}
        self.checker.setEnabled(False)
        self._say(note="Checking…")

        def run():
            ok, words = health.check(config)
            try:
                self.tested.emit(ok, words)
            except RuntimeError:
                pass  # the dialog is gone

        threading.Thread(target=run, daemon=True).start()

    def _tested(self, ok, words):
        self.checker.setEnabled(True)
        self._say(note=words) if ok else self._say(error=words)

    def save(self):
        values = self._values()
        if values["ai_provider"] == "gemini" and not (self.has_gemini or "gemini_api_key" in values):
            self._fail("Paste a Gemini key first.")
            return
        if values["ai_provider"] == "ollama" and not ollama_allowed(values["ollama_url"]):
            self._fail("A local model does not fit in this PC's memory. Enter the address of an Ollama "
                       "server on another computer, or choose a cloud provider.")
            return
        try:
            save_ai_settings(values)
        except OSError:
            self._fail("Not saved. The settings file could not be written.")
            return
        self.accept()
        if self.on_change:
            self.on_change()


def open_ai_provider_dialog(parent, on_change=None) -> bool:
    """True when something was chosen and saved."""
    dialog = ProviderDialog(parent, on_change)
    saved = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return saved
