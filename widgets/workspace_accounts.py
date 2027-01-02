"""The workspace's pages for the day and for connected services.

Both talk to the network, so their work runs on a thread of its own and the answer comes back
to the window by a signal. What a service says is shown as plain text only.
"""
from __future__ import annotations

import threading

from PyQt6 import sip
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QApplication, QFileDialog

from core import diagnostics, i18n
from core.integrations import audit, manager
from core.integrations.base import OFF, READ, WRITE, IntegrationError
from widgets.ui_kit import Dropdown, card, label, push, row, sealed

LEVELS = ((OFF, "Off"), (READ, "Read only"), (WRITE, "Read and change"))


def _page():
    from widgets.workspace import Page  # the workspace imports this module

    class Threaded(Page):
        arrived = pyqtSignal(object, str)  # what to call on the window's thread, and with what

        def __init__(self, workspace):
            super().__init__(workspace)
            self.arrived.connect(self._arrive)
            self.cancelled = threading.Event()
            self.destroyed.connect(lambda *_, event=self.cancelled: event.set())
            self.busy = False

        def _arrive(self, show, text: str) -> None:
            # The window may have been closed, and its widgets deleted, while the work was running. An
            # exception escaping into Qt would end the whole app.
            if not (sip.isdeleted(self) or sip.isdeleted(self.status)):
                show(text)

        def tell(self, show, text: str) -> None:
            """Safe from any thread, and after the window has gone."""
            try:
                self.arrived.emit(show, text)
            except RuntimeError:
                pass

        def background(self, work, show, waiting: str = "Working…") -> bool:
            if self.busy:
                self.say("Still busy with the last request.")
                return False
            self.busy = True
            self.say(waiting)

            def done(text):
                self.busy = False
                self.say("")
                show(text)
                self.refresh()

            def run():
                try:
                    text = str(work())
                except IntegrationError as error:
                    text = str(error)
                except Exception as error:  # a page must not take the window down
                    text = f"That did not work ({type(error).__name__})."
                self.tell(done, text)

            threading.Thread(target=run, daemon=True, name="workspace").start()
            return True

    return Threaded


def pages() -> tuple:
    from core import productivity
    from core.workflows import builtin
    Threaded = _page()

    class Today(Threaded):
        name = "Today"

        def build(self):
            frame, box = card("Your day", "Tasks and events on this PC, and what connected accounts add. Reads only.")
            self.view = None
            views = (("Briefing", builtin.daily_briefing), ("Priorities", productivity.priorities),
                     ("Advice", productivity.recommendations), ("Deadlines", productivity.deadlines))
            more = (("Important mail", productivity.inbox_review), ("Meetings", productivity.meeting_prep),
                    ("Unanswered", productivity.follow_ups), ("Project", productivity.project_progress))
            self.views = {}
            for group in (views, more):
                controls = [push(title, lambda work=work: self.look(work), "primary" if title == "Briefing" else "")
                            for title, work in group]
                self.views.update({c.text(): c for c in controls})
                self.buttons(box, *controls)
            self.view = self.reader(box, "Your day")
            self.view.setMinimumHeight(340)
            self.box.addWidget(frame)
            self._shown = False

        def look(self, work):
            self.background(work, self.view.setPlainText)

        def refresh(self):
            if not self._shown:  # once; after that the buttons bring it up to date
                self._shown = True
                self.look(builtin.daily_briefing)

    class Services(Threaded):
        name = "Services"
        code = pyqtSignal(str, str)

        def build(self):
            frame, box = card("Connected services", "Sign-ins are stored on this PC, encrypted for your Windows "
                                                    "account. Every change asks on screen first.")
            self.list = self.listing(box, "Accounts", 170)
            self.list.currentItemChanged.connect(lambda *_: self.show_account())
            self.box.addWidget(frame)
            frame, box = card("The selected account")
            self.setup = label("", "hint")
            box.addWidget(self.setup)
            self.levels = {}
            self.rows = {}
            for service in manager.services().values():
                choice = Dropdown()
                choice.setAccessibleName(f"Access for {service.name}")
                for value, text in LEVELS:
                    choice.addItem(text, value)
                name = label(service.name)
                line = row(name)
                line.addStretch()
                line.addWidget(choice)
                box.addLayout(line)
                self.levels[service.id], self.rows[service.id] = choice, (name, choice)
            self.client_id = self.entry("Client ID")
            self.client_secret = self.entry("Client secret")
            self.token = self.entry("Token")
            box.addWidget(self.client_id)
            self.beside = {}  # the Show button of each hidden field
            for edit in (self.client_secret, self.token):
                line = sealed(edit)
                self.beside[edit] = line.itemAt(1).widget()
                box.addLayout(line)
            self.sign_in = push("Sign in with browser", lambda: self.connect_account("oauth"), "primary")
            self.with_code = push("Sign in with a code", lambda: self.connect_account("device"))
            self.with_token = push("Connect with token", lambda: self.connect_account("token"), "primary")
            self.buttons(box, self.sign_in, self.with_code, self.with_token)
            self.apply = push("Save access", self.save_levels)
            self.check = push("Check connection", self.check_account)
            self.remove = push("Disconnect", self.disconnect, "danger")
            self.buttons(box, self.apply, self.check, self.remove)
            self.box.addWidget(frame)
            frame, box = card("Log", "What was asked of which service and how it went. Never the contents.")
            self.log = self.reader(box, "Service log")
            self.box.addWidget(frame)
            self.code.connect(self.show_code)
            self._account = None

        def refresh(self):
            from widgets.workspace import _items
            entries = []
            for account in manager.accounts().values():
                state = manager.status(account.id)
                detail = " " + i18n.tr("as {who}", who=state["identity"]) if state["identity"] and state["state"] == "connected" else ""
                problem = f" — {state['problem']}" if state["problem"] else ""
                services = ", ".join(s.name for s in manager.of_account(account.id))
                entries.append((account.id, f"{account.name}: {i18n.tr(state['state'].replace('_', ' '))}{detail}{problem}\n{services}"))
            _items(self.list, entries, "No connectors are installed.")
            if self.list.currentRow() < 0 and self.list.count():
                self.list.setCurrentRow(0)
            self.log.setPlainText("\n".join(map(audit.text, audit.entries(100))) or "Nothing yet.")

        def show_account(self):
            from widgets.workspace import _chosen
            account = manager.accounts().get(_chosen(self.list))
            if account is None:
                return
            changed = account.id != self._account
            self._account = account.id
            state = manager.status(account.id)
            self.setup.setText(account.setup)
            for service_id, widgets in self.rows.items():
                mine = service_id in state["levels"]
                for widget in widgets:
                    widget.setVisible(mine)
                if mine and changed:
                    current = state["levels"][service_id]
                    wanted = current if state["state"] != "not connected" else READ
                    self.levels[service_id].setCurrentIndex([v for v, _ in LEVELS].index(wanted))
            if changed:
                for edit in (self.client_id, self.client_secret, self.token):
                    edit.clear()
            oauth = "oauth" in account.methods or "device" in account.methods
            self._visible(self.client_id, oauth)
            self._visible(self.client_secret, account.needs_secret)
            self._visible(self.token, "token" in account.methods)
            self.sign_in.setVisible("oauth" in account.methods)
            self.with_code.setVisible("device" in account.methods)
            self.with_token.setVisible("token" in account.methods)
            connected = state["state"] != "not connected"
            for control in (self.apply, self.check, self.remove):
                control.setEnabled(connected)

        def _visible(self, edit, on: bool) -> None:
            edit.setVisible(on)
            if edit in self.beside:
                self.beside[edit].setVisible(on)

        def chosen_levels(self) -> dict:
            return {s.id: self.levels[s.id].currentData() for s in manager.of_account(self._account or "")}

        def connect_account(self, method):
            account_id, levels = self._account, self.chosen_levels()
            values = dict(client_id=self.client_id.text(), client_secret=self.client_secret.text(),
                          token=self.token.text())
            if not account_id:
                return

            def work():
                who = manager.connect(account_id, levels, method, cancelled=self.cancelled.is_set,
                                      show_code=lambda code, address: self.code.emit(code, address), **values)
                return f"Connected as {who}."

            def show(text):
                self.say(text)
                if text.startswith("Connected"):
                    self.client_secret.clear()
                    self.token.clear()
            self.background(work, show, "Signing in. Finish in your browser; this waits a few minutes.")

        def show_code(self, code, address):
            QApplication.clipboard().setText(code)
            self.say(f"Open {address} and enter the code {code} (copied).")

        def save_levels(self):
            def work():
                for service_id, wanted in self.chosen_levels().items():
                    manager.set_level(service_id, wanted)
                return "Saved."
            self.do(work)

        def check_account(self):
            account_id = self._account
            self.background(lambda: manager.health(account_id)[1], self.say, "Checking…")

        def disconnect(self):
            account_id = self._account
            if account_id and self.sure(self.remove, account_id):
                self.background(lambda: manager.disconnect(account_id), self.say, "Disconnecting…")

    class System(Threaded):
        name = "System"

        def build(self):
            frame, box = card("Health", "What the app and its connections are doing. No contents of yours.")
            self.view = self.reader(box, "Health report")
            self.view.setMinimumHeight(340)
            self.buttons(box, push("Check again", self.check, "primary"),
                         push("Check the AI provider", self.check_provider), push("Save diagnostics…", self.save))
            box.addWidget(label("The saved file has keys, addresses and your name taken out. "
                                "Read it before you share it.", "hint"))
            self.box.addWidget(frame)
            self._checked = False

        def refresh(self):
            if not self._checked:
                self.check()

        def check(self):
            self._checked = True
            self.background(diagnostics.report, self.view.setPlainText, "Checking…")

        def check_provider(self):
            def work():
                from core.providers import health
                from memory.config_manager import load_api_keys
                works, said = health.check(load_api_keys())
                return ("Working. " if works else "Not working. ") + said
            self.background(work, self.say, "Asking the AI provider…")

        def save(self):
            path, _ = QFileDialog.getSaveFileName(self, "Save diagnostics", "assistant-worker-diagnostics.txt",
                                                  "Text (*.txt)")
            if path:
                self.background(lambda: f"Saved to {diagnostics.export(path)}.", self.say, "Saving…")

    return Today, Services, System
