"""Everything the assistant has stored about the user, and the way to make it forget."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.providers import history
from memory import memory_manager
from widgets.icons import IconButton
from widgets.sheet import Sheet
from widgets.ui_kit import label, push


def _day(stored):
    try:
        date = datetime.strptime(stored, "%Y-%m-%d")
    except ValueError:
        return stored
    return f"{date.day} {date:%B}" + (f" {date.year}" if date.year != datetime.now().year else "")


class _Fact(QWidget):
    """One stored fact. Forgetting it can be taken back until the panel is closed."""

    def __init__(self, fact):
        super().__init__()
        self.fact = fact
        name = fact["key"].replace("_", " ")
        self._name = name[:1].upper() + name[1:]
        layout, line = QVBoxLayout(self), QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        line.setSpacing(10)
        self.title = label(self._name, "section")
        line.addWidget(self.title, stretch=1)
        self.date = label(_day(fact["updated"]), "hint")
        self.date.setWordWrap(False)
        line.addWidget(self.date)
        self.drop = IconButton("close", f"Forget: {self._name}", self._forget, size=26)
        self.drop.quiet = True
        line.addWidget(self.drop)
        self.back = push("Undo", self._remember)
        self.back.setAccessibleName(f"Remember again: {self._name}")
        self.back.hide()
        line.addWidget(self.back)
        layout.addLayout(line)
        self.value = label(fact["value"])
        self.value.setWordWrap(True)
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.value)

    def _show(self, kept):
        for part in (self.value, self.date, self.drop):
            part.setVisible(kept)
        self.back.setVisible(not kept)
        self.title.setText(self._name if kept else f"{self._name} is forgotten.")
        (self.drop if kept else self.back).setFocus()

    def _forget(self):
        memory_manager.forget(self.fact["key"], self.fact["category"])
        self._show(False)

    def _remember(self):
        memory_manager.remember(self.fact["key"], self.fact["value"], self.fact["category"])
        self._show(True)


class MemorySheet(Sheet):
    def __init__(self, parent):
        super().__init__(parent, "Memory", width=520)
        facts = memory_manager.all_entries_for_ui()
        self.body.addWidget(label(
            f"{len(facts)} {'thing' if len(facts) == 1 else 'things'} about you, newest first. They are kept on this "
            "PC, and the AI you chose sees them when it answers." if facts else
            "Nothing yet. Tell the assistant something worth remembering, such as “Remember that I am vegetarian”.",
            "hint"))
        self.facts = []
        for fact in facts:
            self.body.addSpacing(4)
            self.facts.append(_Fact(fact))
            self.body.addWidget(self.facts[-1])
        self.said = QLabel()
        self.footer.addWidget(push("Clear the last conversation", self._clear))
        self.footer.addWidget(self.said, stretch=1)
        self.said.setToolTip("The last chat with OpenAI, Claude or Ollama. Memory, tasks and notes are kept.")

    def _clear(self):
        self.said.setText(history.clear().split(". ")[0].rstrip(".") + ".")
        QTimer.singleShot(4000, self.said.clear)
