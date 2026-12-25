"""Pick the AI provider, its model and key."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QButtonGroup, QDialog, QLineEdit, QRadioButton, QStackedWidget,
                             QVBoxLayout, QWidget)

from core.providers import NAMES, current_provider, ollama_allowed
from memory.config_manager import load_api_keys, save_ai_settings
from theme import C
from widgets.ui_kit import Dialog, field, ink_on, label, push, row, sealed, sheet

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
        self.setMinimumHeight(58)

    def sizeHint(self):
        return QSize(440, 58)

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
            painter.drawText(text, Qt.AlignmentFlag.AlignBottom, self.hint)
            painter.setPen(QColor(C.GREEN if self.status == "Key saved" else C.TEXT_DIM))
            painter.drawText(text, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight, self.status)
            font = QFont("Segoe UI", 10)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(QColor(C.TEXT))
            painter.drawText(text, Qt.AlignmentFlag.AlignTop, self.text())
        finally:
            painter.end()


class ProviderDialog(Dialog):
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
        layout.addStretch()
        self.error = label("", "error")
        self.error.hide()
        self.add_footer(row(self.error))  # beside the buttons, where it is seen without scrolling
        save = push("Save", self.save, "primary")
        save.setDefault(True)
        self.buttons = row(push("Cancel", self.reject), save, stretch_first=True)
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
        self.fit(500, self.page.heightForWidth(500) + 28 + self.buttons.sizeHint().height())
        super().showEvent(event)

    def _choose(self, number, on):
        if on:
            self.pages.setCurrentIndex(number)
            self.error.hide()

    def provider(self):
        return list(NAMES)[self.group.checkedId()]

    def _fail(self, message):
        self.error.setText(message)
        self.error.show()

    def save(self):
        values = {name: edit.text().strip() for name, edit in self.fields.items()}
        values["ai_provider"] = self.provider()
        for name in ("gemini_api_key", "openai_api_key", "anthropic_api_key"):
            if not values[name]:
                del values[name]  # keep the stored key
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
