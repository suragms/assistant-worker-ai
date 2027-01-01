"""Everything the assistant has stored about the user, and the way to make it forget."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from core.providers import history
from memory import commands, memory_manager
from widgets import localize
from widgets.icons import IconButton
from widgets.sheet import Sheet
from widgets.ui_kit import label, push


def _day(stored):
    try:
        date = datetime.strptime(stored, "%Y-%m-%d")
    except ValueError:
        return stored
    return f"{date.day} {date:%B}" + (f" {date.year}" if date.year != datetime.now().year else "")


def _about(fact):
    """What is special about a fact, in words."""
    said = ["A guess, not confirmed."] if fact.get("source") == "inferred" else []
    if fact.get("was"):
        said.append(f"Before {_day(fact['was'][-1]['until'])}: {fact['was'][-1]['value']}")
    if fact.get("disputed"):
        said.append(f"Something newer suggests: {fact['disputed']}. Yours is used until you choose.")
    said += ["Kept as important."] if fact["important"] else []
    if fact["expired"]:
        said.append(f"No longer used: it was only until {_day(fact['expires'])}.")
    elif fact["expires"]:
        said.append(f"Only until {_day(fact['expires'])}.")
    return " ".join(said)


class _Fact(QWidget):
    """One stored fact. Forgetting it can be taken back until the panel is closed."""

    def __init__(self, fact):
        super().__init__()
        self.fact, self.removed = fact, None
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
        self.about = label(_about(fact), "hint")
        self.about.setVisible(bool(self.about.text()))
        layout.addWidget(self.about)
        self.right = push("That’s right", self._confirm)
        self.right.setAccessibleName(f"Confirm: {self._name}")
        self.right.setVisible(fact.get("source") == "inferred")
        self.newer = push("Use the new one", lambda: self._settle(True))
        self.newer.setAccessibleName(f"Use the new one: {self._name}")
        self.mine = push("Keep mine", lambda: self._settle(False))
        self.mine.setAccessibleName(f"Keep mine: {self._name}")
        for button in (self.newer, self.mine):
            button.setVisible(bool(fact.get("disputed")))
        self.edit = push("Edit", self._edit)
        self.edit.setAccessibleName(f"Edit: {self._name}")
        self.field = QLineEdit(fact["value"])
        self.field.setAccessibleName(f"New wording: {self._name}")
        self.field.returnPressed.connect(self._save)
        self.save = push("Save", self._save, "primary")
        self.field.hide()
        self.save.hide()
        actions = QHBoxLayout()
        actions.addWidget(self.field, stretch=1)
        actions.addWidget(self.save)
        actions.addStretch()
        actions.addWidget(self.right)
        actions.addWidget(self.newer)
        actions.addWidget(self.mine)
        actions.addWidget(self.edit)
        layout.addLayout(actions)

    def _changed(self):
        """Read the fact again after a confirmation or an edit."""
        fact = next((f for f in memory_manager.all_entries_for_ui()
                     if (f["category"], f["key"]) == (self.fact["category"], self.fact["key"])), None)
        if fact:
            self.fact = fact
            self.value.setText(fact["value"])
            self.field.setText(fact["value"])
            self.about.setText(_about(fact))
            self.about.setVisible(bool(self.about.text()))
            self.right.setVisible(fact.get("source") == "inferred")
            for button in (self.newer, self.mine):
                button.setVisible(bool(fact.get("disputed")))

    def _settle(self, use_new):
        try:
            memory_manager.settle(self.fact["category"], self.fact["key"], use_new)
        except OSError:
            self.title.setText(f"{self._name} could not be saved.")
            return
        self._changed()

    def _confirm(self):
        try:
            memory_manager.confirm_fact(self.fact["category"], self.fact["key"])
        except OSError:
            self.title.setText(f"{self._name} could not be saved.")
            return
        self._changed()

    def _edit(self):
        self.field.show()
        self.save.show()
        self.field.setFocus()

    def _save(self):
        try:
            done = memory_manager.correct_fact(self.fact["category"], self.fact["key"], self.field.text())
        except OSError:
            done = False
        if not done:
            self.about.setText("Not saved: it is empty, or looks like a password, key or card number.")
            self.about.show()
            return
        self.field.hide()
        self.save.hide()
        self._changed()

    def _show(self, kept):
        for part in (self.value, self.date, self.drop, self.edit):
            part.setVisible(kept)
        self.about.setVisible(kept and bool(self.about.text()))
        self.right.setVisible(kept and self.fact.get("source") == "inferred")
        for button in (self.newer, self.mine):
            button.setVisible(kept and bool(self.fact.get("disputed")))
        if not kept:
            self.field.hide()
            self.save.hide()
        self.back.setVisible(not kept)
        self.title.setText(self._name if kept else f"{self._name} is forgotten.")
        (self.drop if kept else self.back).setFocus()

    def _forget(self):
        try:
            self.removed = memory_manager.take(self.fact["category"], self.fact["key"])
        except OSError:
            self.title.setText(f"{self._name} could not be forgotten.")
            return
        self._show(False)

    def _remember(self):
        if self.removed is not None:
            try:
                memory_manager.put_back(self.fact["category"], self.fact["key"], self.removed)
            except OSError:
                self.title.setText(f"{self._name} could not be brought back.")
                return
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

        self.said = label("", "hint")  # what came of a button, above the buttons
        self.said.hide()
        self.clear = push("Clear the last conversation", self._clear)
        self.clear.setToolTip("The last chat with OpenAI, Claude or Ollama. Memory, tasks and notes are kept.")
        self.wipe = push("Forget everything", self._wipe)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.clear)
        buttons.addStretch()
        buttons.addWidget(push("Save a copy", self._export))
        buttons.addWidget(self.wipe)
        column = QVBoxLayout()
        column.setSpacing(8)
        column.addWidget(self.said)
        column.addLayout(buttons)
        self.footer.addLayout(column)
        self._calm = QTimer(self)  # an unanswered "forget everything" is taken back
        self._calm.setSingleShot(True)
        self._calm.timeout.connect(self._stand_down)

    def _say(self, text):
        self.said.setText(text)
        self.said.setVisible(bool(text))
        if self.isVisible():
            self._place()

    def _clear(self):
        self._say(history.clear().split(". ")[0].rstrip(".") + ".")

    def _export(self):
        try:
            self._say(f"Saved to {memory_manager.export_memory()}")
        except OSError as error:
            self._say(f"The copy could not be saved. {error}")

    def _wipe(self):
        """Asks once more, on the button itself, before anything is removed."""
        if not self._calm.isActive():
            self.clear.hide()  # one question at a time, and room for it
            self.wipe.setText("Yes, forget everything")
            self.wipe.setAccessibleName(localize.source(self.wipe))
            self._calm.start(10_000)
            self._say("Every fact, my notes on past sessions and the last conversation will be removed. "
                      "This cannot be undone.")
            return
        self._stand_down()
        try:
            done = commands.forget_everything()
        except OSError as error:
            self._say(f"Nothing was removed. {error}")
            return
        for fact in self.facts:
            fact.hide()
        self._say(done)

    def _stand_down(self):
        self._calm.stop()
        self.clear.show()
        self.wipe.setText("Forget everything")
        self.wipe.setAccessibleName(localize.source(self.wipe))
        self._say("")
