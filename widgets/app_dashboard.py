"""The home dashboard: what is going on, and the shortest way into each part of the app."""
from __future__ import annotations

from datetime import datetime

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from core import i18n, jobs, notifications, planner
from core.agents.registry import AGENTS
from core.integrations import manager
from theme import C, DISPLAY_FONT
from widgets import localize
from widgets.app_common import Screen, actions, lines, titled
from widgets.stage import greeting
from widgets.ui_kit import label, push

_SHOWN = 4
# key, title, button, where the button leads
CARDS = (("tasks", "Active tasks", "Open Task Manager", "tasks"),
         ("recent", "Recent activity", "Open Task Manager", "tasks"),
         ("connected", "Connected integrations", "Open Integrations", "integrations"),
         ("agents", "Agent status", "Open Agent Command Center", "agents"),
         ("overview", "Productivity overview", "Open planner", "planner"))
# words, and the place they open; without one, the words are asked of the assistant
QUICK = (("What's my day?", ""), ("Review a code project", "coding"), ("Start research", "research"),
         ("Add a document", "knowledge"))


class Dashboard(Screen):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.welcome = QLabel()
        self.welcome.setStyleSheet(f'color: {C.WHITE}; background: transparent; font: 600 22pt "{DISPLAY_FONT}";')
        self.welcome.setWordWrap(True)
        self.welcome.setProperty("i18n_verbatim", True)  # put together in `refresh`, with the user's name
        self.state = label("", "hint")
        self.state.setProperty("i18n_verbatim", True)
        self.box.addWidget(self.welcome)
        self.box.addWidget(self.state)

        frame, box = titled("Quick conversation")
        row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Ask anything, or say what to do")
        self.entry.setAccessibleName("Quick conversation")
        self.entry.returnPressed.connect(self.ask)
        row.addWidget(self.entry, 1)
        row.addWidget(push("Send", self.ask, "primary"))
        row.addWidget(push("Talk", self.talk))
        box.addLayout(row)
        self.box.addWidget(frame)

        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        self.cards, self.boxes = [], {}
        for key, title, button, target in CARDS:
            frame, box = titled(title)
            inner = QVBoxLayout()
            inner.setSpacing(4)
            box.addLayout(inner)
            box.addStretch()
            open_it = window._open_planner if target == "planner" else (lambda t=target: window.show_page(t))
            box.addLayout(actions((button, open_it)))
            self.boxes[key] = inner
            self.cards.append(frame)
        frame, box = titled("Quick actions")
        for words, place in QUICK:
            work = (lambda w=words: self.send(w)) if not place else (lambda p=place: window.show_page(p))
            box.addWidget(push(words, work))
        self.cards.append(frame)
        self.box.addLayout(self.grid)
        self.box.addStretch()
        self._columns = 0
        self._arrange()
        self.clock = QTimer(self)
        self.clock.setInterval(5000)
        self.clock.timeout.connect(lambda: self.isVisible() and self.refresh())
        self.clock.start()

    def _arrange(self) -> None:
        columns = 3 if self.width() >= 1000 else 2 if self.width() >= 640 else 1
        if columns == self._columns:
            return
        self._columns = columns
        for number, frame in enumerate(self.cards):
            self.grid.addWidget(frame, number // columns, number % columns)
        for column in range(3):
            self.grid.setColumnStretch(column, 1 if column < columns else 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def ask(self) -> None:
        text = self.entry.text().strip()
        if text:
            self.entry.clear()
            self.send(text)

    def send(self, text: str) -> None:
        self.window_.show_page("assistant")
        self.window_._ask(i18n.translate(text))

    def talk(self) -> None:
        self.window_.show_page("voice")
        self.window_._on_talk_clicked()

    def refresh(self) -> None:
        window = self.window_
        name = window._stage.name
        hello = greeting("", datetime.now())
        said = i18n.translate(hello)
        self.welcome.setText(f"{said[:-1]}, {name}." if name and said.endswith(".") else said)
        state = localize.source(window._voice_state_label)
        self.state.setText(f"{i18n.tr('Assistant status')}: {i18n.translate(state)}")
        manager_ = jobs.get_manager()
        running = [f"{job.title} ({i18n.translate(job.state.title())})" for job in manager_.running()]
        open_tasks = planner.open_tasks()
        lines(self.boxes["tasks"], (running + [t["text"] for t in open_tasks])[:_SHOWN], "Nothing is running.")
        lines(self.boxes["recent"], [f"{s['at'][11:16]}  {s['title']}"
                                     for s in reversed(notifications.history()[-_SHOWN:])], "Nothing yet.")
        linked = [account.name for account in manager.accounts().values() if manager.connected(account.id)]
        lines(self.boxes["connected"], linked[:_SHOWN], "No accounts are connected.")
        busy = [job.title for job in manager_.running()]
        lines(self.boxes["agents"],
              [i18n.tr("{count} agents available", count=len(AGENTS)),
               i18n.tr("{count} working now", count=len(busy))], "", translated=True)
        finished = sum(job.state == jobs.DONE for job in manager_.all())
        lines(self.boxes["overview"],
              [i18n.ntr("{count} open task", "{count} open tasks", len(open_tasks)),
               i18n.ntr("{count} upcoming reminder", "{count} upcoming reminders", len(planner.upcoming())),
               i18n.ntr("{count} job finished", "{count} jobs finished", finished)], "", translated=True)
