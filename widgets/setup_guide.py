"""The first-start steps. Every one can be skipped and opened again from Settings."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import QFileDialog, QPlainTextEdit

from core import version
from theme import C
from widgets.ui_kit import Dialog, label, push, row, sheet


def _compatibility() -> str:
    import platform
    import shutil
    free = shutil.disk_usage(Path.home()).free / 1024 ** 3
    windows = platform.system() == "Windows"
    return (f"System: {platform.system()} {platform.release()} ({platform.machine()})\n"
            + ("This is the supported system." if windows and int(platform.release().split('.')[0] or 0) >= 10
               else "Only Windows 10 and 11 are supported. Some features will not work here.")
            + f"\nFree space: {free:.1f} GB")


def _health() -> str:
    from core import health
    return health.describe(health.check())


def _provider() -> str:
    from core.health import _provider as check
    found = check()
    return (f"{found['detail']}\n{found['advice']}\n\nGemini gives live voice. OpenAI, Claude and Ollama work too, "
            "and simple commands work offline with no account. Use “Test connection” in the provider window.")


def _workspace() -> str:
    from core.knowledge import projects
    listed = "\n".join(f"- {p['name']}: {p['folder']}" for p in projects.all_projects()[:8] if p["folder"])
    return ("Optionally choose a folder you work in, so it can find your project. Nothing in it is read or "
            f"changed until you ask.\n\n{listed or 'No folder chosen.'}")


STEPS = (
    (f"Welcome to {version.PRODUCT}", lambda: f"{version.TAGLINE}\n\nThese steps set it up. Each is optional: skip "
     "what you do not want. No step turns on a permission by itself.", None),
    ("This PC", _compatibility, None),
    ("AI provider and key", _provider, ("Choose provider and key", "open_provider")),
    ("Voice and microphone", lambda: "The microphone is used only in a voice session or with push to talk (Ctrl+Space). "
     "F4 mutes it. Windows may ask you to allow it: Settings, Privacy & security, Microphone.",
     ("Audio devices", "open_audio")),
    ("Screen access", lambda: "The screen is captured only when you share it or ask about it. You can leave sharing off "
     "and name apps and windows that are never captured.", ("Screen && privacy", "open_screen")),
    ("Workspace folder", _workspace, ("Choose a folder", "choose_folder")),
    ("Privacy", lambda: "Everything is kept on this PC. There is no telemetry. What you ask an online AI is sent to "
     "that provider. Workspace, Privacy shows what is on, what is kept, and backups.", None),
    ("Health check", _health, None),
    ("Ready", lambda: "Type or talk. The Workspace (Ctrl+Shift+W) has tasks, workflows and settings.", None),
)


class SetupGuide(Dialog):
    def __init__(self, parent=None, open_provider=lambda: None, open_screen=lambda: None, open_audio=lambda: None):
        super().__init__(parent)
        self.setWindowTitle("Setup guide")
        self.setStyleSheet(sheet() + f"QPlainTextEdit {{ color: {C.TEXT}; background: {C.PANEL2}; "
                           f"border: 1px solid {C.BORDER}; border-radius: 8px; padding: 8px; }}")
        self.actions = {"open_provider": open_provider, "open_screen": open_screen, "open_audio": open_audio,
                        "choose_folder": self.choose_folder}
        self.step = 0
        box = self.layout()
        if box is None:
            from PyQt6.QtWidgets import QVBoxLayout
            box = QVBoxLayout(self)
        box.setContentsMargins(24, 20, 24, 16)
        self.title = label("", "title")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("About this step")
        self.action = push("", self.act)
        self.previous = push("Back", self.back)
        self.next = push("Next", self.forward, "primary")
        box.addWidget(self.title)
        box.addWidget(self.text, 1)
        box.addLayout(row(self.action))
        box.addLayout(row(self.previous, push("Finish later", self.close), self.next, stretch_first=True))
        self.resize(520, 420)
        self.show_step()

    def show_step(self):
        title, text, action = STEPS[self.step]
        self.title.setText(title)
        try:
            self.text.setPlainText(text())
        except Exception as error:  # a failed check is said, and the guide goes on
            self.text.setPlainText(f"This could not be checked: {error}")
        self.action.setVisible(action is not None)
        if action:
            self.action.setText(action[0])
        self.previous.setEnabled(self.step > 0)
        self.next.setText("Done" if self.step == len(STEPS) - 1 else "Next")

    def act(self):
        action = STEPS[self.step][2]
        if action:
            self.actions[action[1]]()
            self.show_step()

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder you work in")
        if folder:
            from core.knowledge import projects
            projects.add(Path(folder).name, folder)

    def back(self):
        self.step = max(0, self.step - 1)
        self.show_step()

    def forward(self, checked=False) -> bool:
        """The next step; False when that was the last one."""
        if self.step < len(STEPS) - 1:
            self.step += 1
            self.show_step()
            return True
        from memory.config_manager import _patch_config
        _patch_config(onboarded=True)
        self.accept()
        return False
