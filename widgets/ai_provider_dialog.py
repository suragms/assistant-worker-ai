"""Pick the AI provider, its model and key."""
from __future__ import annotations

from PyQt6.QtWidgets import QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton

from core.providers import NAMES, current_provider, ollama_allowed
from memory.config_manager import load_api_keys, save_ai_settings


def open_ai_provider_dialog(parent, on_change=None) -> None:
    config = load_api_keys()
    dialog = QDialog(parent)
    dialog.setWindowTitle("AI provider")
    dialog.setMinimumWidth(460)
    layout = QFormLayout(dialog)

    provider = QComboBox()
    for key, label in NAMES.items():
        provider.addItem(label, key)
    provider.setCurrentIndex(provider.findData(current_provider(config)))
    layout.addRow("Provider", provider)

    def field(label, name, placeholder=""):
        edit = QLineEdit(str(config.get(name, "")))
        edit.setPlaceholderText(placeholder)
        layout.addRow(label, edit)
        return edit

    def secret(label, name):
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setPlaceholderText("Saved — leave empty to keep" if config.get(name) else "Paste your key")
        layout.addRow(label, edit)
        return edit

    fields = {
        "openai_api_key": secret("OpenAI key", "openai_api_key"),
        "openai_model": field("OpenAI model", "openai_model", "model name from your account"),
        "openai_url": field("OpenAI server", "openai_url", "https://api.openai.com"),
        "anthropic_api_key": secret("Claude key", "anthropic_api_key"),
        "claude_model": field("Claude model", "claude_model", "claude-opus-5-6"),
        "ollama_model": field("Ollama model", "ollama_model", "model you have pulled"),
        "ollama_url": field("Ollama server", "ollama_url", "http://localhost:11434"),
    }
    note = QLabel("Gemini gives real-time voice (its key is set during setup).\n"
                  "The others recognise speech on this PC, then send the text to the provider, "
                  "so replies are slower.\nA shared screen picture is sent only if you turned "
                  "live screen pictures on.")
    note.setWordWrap(True)
    layout.addRow(note)

    def save():
        values = {name: edit.text().strip() for name, edit in fields.items()}
        for name in ("openai_api_key", "anthropic_api_key"):
            if not values[name]:
                del values[name]  # keep the stored key
        values["ai_provider"] = provider.currentData()
        if values["ai_provider"] == "ollama" and not ollama_allowed(values["ollama_url"]):
            QMessageBox.warning(dialog, "Not enough memory",
                                "A local model does not fit on this PC. Enter the address of an "
                                "Ollama server on another computer, or choose a cloud provider.")
            return
        try:
            save_ai_settings(values)
        except OSError:
            QMessageBox.warning(dialog, "Not saved", "The settings file could not be written.")
            return
        dialog.accept()
        if on_change:
            on_change()

    button = QPushButton("Save")
    button.clicked.connect(save)
    layout.addRow(button)
    dialog.exec()
