"""Switch plugins on and off, and fill in what they need to know."""
from __future__ import annotations

import re
import threading

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit

from memory.config_manager import save_plugin_config, save_plugin_enabled
from theme import C
from widgets.sheet import Sheet
from widgets.ui_kit import Dropdown, Switch, field, label, push, sealed


def _in_short(description):
    """The first sentence; the rest is written for the model."""
    first = re.split(r"(?<=[.!?])\s", " ".join(description.split()), maxsplit=1)[0]
    return first if len(first) <= 140 else first[:137].rsplit(" ", 1)[0] + "…"


class PluginsSheet(Sheet):
    """`plugins` is a list of dicts from PluginRegistry.list_for_ui, `sections` the settings that
    they declare. It knows nothing about any particular plugin."""

    changed = pyqtSignal()  # on closing, when a plugin was switched on or off
    _tested = pyqtSignal(str, bool, str)

    def __init__(self, parent, plugins, sections):
        super().__init__(parent, "Plugins", width=480)
        self._sections, self._editors, self._said, self._switched = sections, {}, {}, False
        self._tested.connect(self._say)
        if not plugins:
            self.body.addWidget(label("No plugins yet. Put one into the folder “plugins” and start the app again. "
                                      "The file _template.py there shows how one is made.", "hint"))
        for plugin in plugins:
            name = plugin["name"].replace("_", " ")
            name = name[:1].upper() + name[1:]
            if plugin["valid"]:
                switch = Switch(name, _in_short(plugin["description"]))
                switch.setToolTip(plugin["description"])
                switch.setChecked(plugin["enabled"])
                switch.clicked.connect(lambda on, one=plugin["name"]: self._switch(one, on))
                self.body.addWidget(switch)
            else:
                self.body.addWidget(label(name))
                self.body.addWidget(label(f"{plugin['file']} cannot be used. {plugin['error']}", "error"))
        for section in sections:
            self._section(section)
        if sections:
            self.primary = push("Save", self._save, "primary")
            self.footer.addStretch()
            self.footer.addWidget(push("Cancel", self.leave))
            self.footer.addWidget(self.primary)

    def _switch(self, name, on):
        save_plugin_enabled(name, on)
        self._switched = True

    def dismiss(self):
        if self._switched:
            self._switched = False
            self.changed.emit()
        super().dismiss()

    def _section(self, section):
        space = section["namespace"]
        self.body.addSpacing(10)
        self.body.addWidget(label(section.get("title") or space, "section"))
        for one in section.get("fields") or []:
            if not isinstance(one, dict) or not one.get("key"):
                continue
            key, kind, text = one["key"], str(one.get("type") or "text").lower(), one.get("label") or one["key"]
            stored = (section.get("values") or {}).get(key, one.get("default"))
            if kind == "toggle":
                editor = Switch(text)
                editor.setChecked(bool(stored))
                self.body.addWidget(editor)
            elif kind == "choice":
                editor = field(self.body, text, Dropdown())
                editor.addItems([str(option) for option in one.get("options", [])])
                if stored is not None:
                    editor.setCurrentText(str(stored))
            else:
                editor = QLineEdit("" if stored is None else str(stored))
                editor.setPlaceholderText(str(one.get("placeholder") or ""))
                if kind == "password":
                    editor.setAccessibleName(text)
                    self.body.addWidget(label(text))
                    self.body.addLayout(sealed(editor))
                else:
                    field(self.body, text, editor)
            self._editors[space, key] = editor
        said = label("", "hint")
        action = section.get("action")
        if isinstance(action, dict) and callable(action.get("run")):
            line = QHBoxLayout()
            line.addWidget(push(str(action.get("label") or "Test"), lambda: self._try(space, action["run"])))
            line.addWidget(said, stretch=1)
            self.body.addLayout(line)
        else:
            self.body.addWidget(said)
        self._said[space] = said

    def _values(self, space):
        return {key: editor.isChecked() if isinstance(editor, Switch) else
                editor.currentText() if isinstance(editor, Dropdown) else editor.text().strip()
                for (owner, key), editor in self._editors.items() if owner == space}

    def _save(self):
        for section in self._sections:
            save_plugin_config(section["namespace"], self._values(section["namespace"]))
        self.dismiss()

    def _try(self, space, run):
        """Save what was typed, then let the plugin check it on another thread."""
        values = self._values(space)
        save_plugin_config(space, values)
        self._said[space].setText("Testing")

        def work():
            try:
                result = run(values)
                good, words = result if isinstance(result, tuple) and len(result) == 2 else (result, result)
            except Exception as error:
                good, words = False, error
            try:
                self._tested.emit(space, bool(good), str(words))
            except RuntimeError:
                pass  # closed in the meantime
        threading.Thread(target=work, daemon=True).start()

    def _say(self, space, good, words):
        self._said[space].setText(words)
        self._said[space].setStyleSheet(f"color: {C.GREEN if good else C.RED};")
