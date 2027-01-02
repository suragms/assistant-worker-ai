"""The workspace window: the day, connected services, background work, research, code, documents,
workflows, memory and settings.

It shows what the app already does by voice and typing, and calls the same functions. Work that
takes time runs as a background job, so the window never waits for it.
"""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                             QPlainTextEdit, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from core import confirm, jobs, notifications, update, version
from core import i18n
from widgets import localize
from theme import C
from widgets import workspace_accounts
from widgets.ui_kit import Dropdown, Dialog, Switch, card, label, push, readable, row, sheet


def _extra_sheet() -> str:
    return f"""
        QListWidget, QPlainTextEdit {{ color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER};
            border-radius: 8px; padding: 4px; font: 10pt "Segoe UI"; }}
        QListWidget:focus, QPlainTextEdit:focus {{ border: 2px solid {C.PRI}; padding: 3px; }}
        QListWidget::item {{ padding: 6px 8px; border-radius: 6px; }}
        QListWidget::item:selected {{ background: {C.PRI_GHO}; color: {C.TEXT}; }}
        QListWidget#nav {{ background: {C.PANEL}; border: none; border-radius: 0; padding: 12px 8px; }}
        QListWidget#nav::item {{ padding: 9px 12px; }}
        QComboBox {{ color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 8px;
            padding: 5px 10px; min-width: 150px; font: 10pt "Segoe UI"; }}
        QComboBox:focus {{ border: 2px solid {C.PRI}; padding: 4px 9px; }}
        QComboBox QAbstractItemView {{ color: {C.TEXT}; background: {C.PANEL2}; selection-background-color: {C.PRI_GHO};
            selection-color: {C.TEXT}; }}
    """


def _items(widget: QListWidget, entries: list, empty: str) -> None:
    """Fill a list with (key, text), keeping the selection; an empty list says what to do instead."""
    chosen = _chosen(widget)
    widget.clear()
    for key, text in entries or [("", empty)]:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, key)
        widget.addItem(item)
        if key and key == chosen:
            widget.setCurrentItem(item)
    localize.refresh_soon(widget)


def _chosen(widget: QListWidget) -> str:
    item = widget.currentItem()
    return (item.data(Qt.ItemDataRole.UserRole) or "") if item else ""


class Page(QWidget):
    """A scrolling page with a title, a line for what happened, and a `refresh` to override."""

    name = ""

    def __init__(self, workspace):
        super().__init__()
        self.setObjectName("page")
        self.workspace = workspace
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("page")
        self.box = QVBoxLayout(inner)
        self.box.setContentsMargins(24, 20, 24, 16)
        self.box.setSpacing(12)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        self.box.addWidget(label(self.name, "title"))
        self.status = label("", "hint")
        self.build()
        self.box.addWidget(self.status)
        self.box.addStretch()

    def build(self):
        pass

    def refresh(self):
        pass

    def say(self, text) -> None:
        self.status.setText(str(text))

    def do(self, work) -> None:
        """Run a quick call, show its answer, and bring the lists up to date."""
        try:
            self.say(work() or "")
        except Exception as error:  # a page must not take the window down
            self.say(f"That did not work: {error}")
        self.refresh()

    def listing(self, box, name: str, height: int = 130) -> QListWidget:
        widget = QListWidget()
        widget.setAccessibleName(name)
        widget.setMinimumHeight(height)
        widget.setWordWrap(True)
        box.addWidget(widget)
        return widget

    def entry(self, placeholder: str) -> QLineEdit:
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setAccessibleName(placeholder)
        return edit

    def reader(self, box, name: str) -> QPlainTextEdit:
        """Plain text only: nothing fetched from outside is ever rendered."""
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setAccessibleName(name)
        view.setMinimumHeight(180)
        box.addWidget(view)
        return view

    def buttons(self, box, *controls) -> None:
        line = row(*controls)
        line.addStretch()
        box.addLayout(line)

    def sure(self, control, key: str) -> bool:
        """The first press asks, the second does it."""
        if control.property("armed") == key:
            control.setProperty("armed", "")
            return True
        control.setProperty("armed", key)
        self.say(f"Press “{control.text()}” again to confirm.")
        return False


class Overview(Page):
    name = "Overview"

    def build(self):
        frame, box = card("How things stand", "Counted from your tasks, goals, projects and workflows.")
        self.figures = self.reader(box, "Progress and the week ahead")
        self.box.addWidget(frame)
        frame, box = card("Goals", "Each is as far along as its milestones.")
        self.goals = self.listing(box, "Goals", 110)
        self.done = push("Next milestone done", self.finish)
        self.drop = push("Remove goal", self.forget, "danger")
        self.buttons(box, self.done, self.drop)
        self.goal = self.entry("New goal")
        self.steps = self.entry("Milestones, separated by ;")
        box.addWidget(self.goal)
        box.addWidget(self.steps)
        self.add = push("Add goal", self.create, "primary")
        self.buttons(box, self.add)
        self.box.addWidget(frame)
        frame, box = card("Projects", "Which need attention, from their folders, your tasks and goals.")
        self.review = push("Review my projects", self.check)
        self.buttons(box, self.review)
        self.projects = self.reader(box, "Project review")
        self.box.addWidget(frame)
        frame, box = card("About you", "What you said, kept apart from what was only guessed.")
        self.profile = self.reader(box, "Your profile")
        self.box.addWidget(frame)
        frame, box = card("Your data", "A readable copy or an encrypted backup goes to Documents. Deleting keeps "
                                       "your files, settings, API keys and sign-ins.")
        self.delete = push("Delete everything", self.wipe, "danger")
        self.buttons(box, push("Export a copy", self.export), push("Encrypted backup", self.backup), self.delete)
        self.box.addWidget(frame)

    def refresh(self):
        from core import goals, insights
        try:
            self.figures.setPlainText(f"{insights.progress()}\n\nThe next seven days\n{goals.week()}")
            self.profile.setPlainText(insights.profile())
            _items(self.goals, [(g["title"], goals.line(g)) for g in goals.all_goals()], "No goals yet.")
        except Exception as error:  # a damaged file must not take the window down
            self.say(f"That could not be read: {error}")

    def create(self):
        from core import goals
        steps = [s.strip() for s in self.steps.text().split(";") if s.strip()]

        def work():
            goals.add(self.goal.text(), milestones=steps)
            self.goal.clear()
            self.steps.clear()
            return "Goal saved."

        self.do(work)

    def finish(self):
        from core import goals
        title = _chosen(self.goals)
        if not title:
            return

        def work():
            waiting = [m["text"] for m in goals.find(title)["milestones"] if not m["done"]]
            if not waiting:
                return "That goal has no milestone left."
            goals.complete(title, waiting[0])
            return f"Done: {waiting[0]}"

        self.do(work)

    def forget(self):
        from core import goals
        title = _chosen(self.goals)
        if title and self.sure(self.drop, title):
            self.do(lambda: goals.remove(title) and "Removed.")

    def check(self):
        from core.knowledge import project_intel
        try:
            self.projects.setPlainText(project_intel.review())
        except Exception as error:
            self.say(f"The projects could not be reviewed: {error}")

    def export(self):
        from core import data_control
        self.do(lambda: f"Saved, unencrypted, to {data_control.export()}")

    def backup(self):
        from core import data_control
        self.do(lambda: f"Encrypted backup saved to {data_control.backup()}")

    def wipe(self):
        from core import data_control
        if self.sure(self.delete, "everything"):
            self.do(data_control.delete_all)


class Activity(Page):
    name = "Activity"

    def build(self):
        frame, box = card("Background work", "Research, code changes, agent plans and workflows.")
        self.list = self.listing(box, "Background work", 180)
        self.list.currentItemChanged.connect(lambda *_: self.show_job())
        self.pause = push("Pause", lambda: self.hold(True))
        self.resume = push("Resume", lambda: self.hold(False))
        self.stop = push("Stop selected", self.cancel, "danger")
        self.buttons(box, self.pause, self.resume, self.stop, push("Stop all", lambda: self.do(
            lambda: f"Stopping {jobs.get_manager().cancel_all()}."), "danger"))
        self.again = push("Retry", self.try_again)
        self.report = push("Save report", self.save_report)
        self.buttons(box, self.again, self.report)
        self.detail = self.reader(box, "Progress and result")
        self.box.addWidget(frame)
        frame, box = card("Unfinished", "Plans and workflows that stopped part-way, also before a restart. Running one "
                                        "again does only what is left. Kept for a week.")
        self.left = self.listing(box, "Unfinished runs", 90)
        self.forget_left = push("Forget", self.forget, "danger")
        self.buttons(box, push("Finish", self.finish, "primary"), self.forget_left)
        self.box.addWidget(frame)
        frame, box = card("History", "How earlier tasks ended, also from before a restart. Not what they produced.")
        self.past = self.listing(box, "Task history", 120)
        self.box.addWidget(frame)
        self._drawn = self._left = None

    def refresh(self):
        from core.agents import checkpoint
        found = jobs.get_manager().all()
        running = {j.data.get("run") for j in jobs.get_manager().running()}
        left = [r for r in checkpoint.unfinished() if r["id"] not in running]
        if left != self._left:
            self._left = left
            _items(self.left, [(r["id"], f"{r['when']}  {r['goal']} — {r['done']} of {r['steps']} steps done")
                               for r in left], "Nothing is left unfinished.")
        _items(self.past, [(e["id"], f"{e['finished'][:16].replace('T', ' ')}  {e['title']} — {i18n.tr(e['state'])}"
                            + (f": {e['error']}" if e["error"] else ""))
                           for e in reversed(jobs.get_manager().history()[-50:])], "Nothing has finished yet.")
        state = [(j.id, j.state, len(j.steps)) for j in found]
        if state != self._drawn:  # redrawing every second would move the reader around
            self._drawn = state
            _items(self.list, [(j.id, f"{j.title} — {i18n.tr(j.state)}" + (f": {j.steps[-1][1]}" if j.steps and j.state == "running"
                                                                  else "")) for j in found],
                   "Nothing has run since the app started.")
            self.show_job()

    def hold(self, pause: bool):
        job_id, manager = _chosen(self.list), jobs.get_manager()
        if pause:
            self.do(lambda: "It pauses before its next step." if manager.pause(job_id) else "It cannot be paused.")
        else:
            self.do(lambda: "Going on." if manager.resume(job_id) else "It is not paused.")

    def finish(self):
        from core.workflows import run
        run_id = _chosen(self.left)
        if run_id:
            self.do(lambda: f"Running what is left: {run.resume(run_id).title}.")

    def forget(self):
        from core.agents import checkpoint
        run_id = _chosen(self.left)
        if run_id and self.sure(self.forget_left, run_id):
            self.do(lambda: checkpoint.forget(run_id) or "Forgotten.")

    def show_job(self):
        job = jobs.get_manager().get(_chosen(self.list))
        live = bool(job) and job.state not in jobs.ENDED
        self.stop.setEnabled(live)
        self.pause.setEnabled(live and job.pausable and job.go.is_set())
        self.resume.setEnabled(live and not job.go.is_set())
        self.again.setEnabled(bool(job) and job.state in (jobs.FAILED, jobs.CANCELLED))
        self.report.setEnabled(bool(job))
        if job is None:
            self.detail.setPlainText("")
            return
        steps = job.data.get("steps") or []
        lines = [f"{s['id']} {s['agent']} · {s['tool']}: {s['status']}"
                 + (f" — {s['error']['message']}" if s.get("error") else "") for s in steps]
        body = str(job.data.get("report") or job.result or (job.error or {}).get("message", ""))
        self.detail.setPlainText("\n".join([*(f"{at[11:19]}  {what}" for at, what in job.steps[-12:]), "", *lines, "", body]).strip())

    def cancel(self):
        job_id = _chosen(self.list)
        self.do(lambda: "Stopping it." if jobs.get_manager().cancel(job_id) else "It is not running.")

    def try_again(self):
        from core import task_report
        job_id = _chosen(self.list)
        if job_id:
            self.do(lambda: f"Trying again: {task_report.retry(job_id).title}.")

    def save_report(self):
        from core import task_report
        from core.documents import export
        job = jobs.get_manager().get(_chosen(self.list))
        if job:
            self.do(lambda: f"Saved: {export.save(task_report.markdown(job), job.title)}")


class Intelligence(Page):
    name = "Intelligence"

    def build(self):
        frame, box = card("Preferences", "Used only after you approve them here. They never override the questions "
                                         "that need your permission.")
        self.wishes = self.listing(box, "Preferences", 120)
        self.approve = push("Approve", lambda: self.decide("approve"), "primary")
        self.reject = push("Reject", lambda: self.decide("reject"))
        self.drop = push("Remove", self.remove, "danger")
        self.buttons(box, self.approve, self.reject, self.drop)
        self.box.addWidget(frame)
        frame, box = card("Feedback", "Kept on this PC. It does not train any model.")
        self.note = self.entry("What went well or badly?")
        box.addWidget(self.note)
        self.good = push("This was good", lambda: self.tell_us(1))
        self.bad = push("This was wrong", lambda: self.tell_us(-1))
        self.buttons(box, self.good, self.bad)
        self.said = self.listing(box, "Recent feedback", 100)
        self.box.addWidget(frame)
        frame, box = card("Agents", "What each may do, how its steps have ended, and which is working now.")
        self.agents = self.listing(box, "Agents", 200)
        self.box.addWidget(frame)
        frame, box = card("Recent notifications", "Which kinds are shown is chosen under Settings.")
        self.alerts = self.listing(box, "Recent notifications", 100)
        self.box.addWidget(frame)
        frame, box = card("Memory and provider")
        self.summary = label("", "hint")
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.box.addWidget(frame)

    def refresh(self):
        from core import feedback
        from core.agents import registry
        from core.providers import describe
        from memory import memory_manager
        from memory.config_manager import load_api_keys
        state = {"pending": "waiting for you", "approved": "in use", "rejected": "rejected"}
        _items(self.wishes, [(p["id"], f"{p['text']} — {i18n.tr(state[p['status']])}" +
                              (i18n.tr(", asked {times} times", times=p["times"]) if p["times"] > 1 else ""))
                             for p in reversed(feedback.preferences())], "No preference has been suggested.")
        _items(self.said, [(f["id"], f"{f['at'][:10]}  {f['kind']}: {f['text']}") for f in feedback.history()[:20]],
               "No feedback yet.")
        ended = feedback.outcomes()
        working = {step["agent"] for job in jobs.get_manager().running() for step in job.data.get("steps", [])
                   if step["status"] == "running"}
        _items(self.agents, [(a.name, f"{a.name}{i18n.tr(' (working now)') if a.name in working else ''}: {i18n.tr(a.does)}" + (
            " — " + i18n.tr("{done} done, {failed} failed", **ended[a.name]) if a.name in ended else ""))
            for a in registry.AGENTS.values()], "")
        _items(self.alerts, [(n["at"], f"{n['at'][5:16].replace('T', ' ')}  {n['title']}: {n['text']}")
                             for n in reversed(notifications.history()[-20:])], "Nothing has been said yet.")
        facts = memory_manager.all_entries_for_ui()
        guesses = sum(f["source"] == "inferred" for f in facts)
        self.summary.setText(f"{len(facts)} facts remembered, {guesses} of them unconfirmed guesses. "
                             f"AI provider: {' · '.join(describe(load_api_keys()))}.")

    def decide(self, what: str):
        from core import feedback
        key = _chosen(self.wishes)
        if key:
            self.do(lambda: (getattr(feedback, what)(key), "Saved.")[1])

    def remove(self):
        from core import feedback
        key = _chosen(self.wishes)
        if key and self.sure(self.drop, key):
            self.do(lambda: "Removed." if feedback.remove(key) else "Not found.")

    def tell_us(self, rating: int):
        from core import feedback
        text = self.note.text().strip()
        if not text:
            self.say("Write a few words first.")
        elif feedback.record(text, rating):
            self.note.clear()
            self.do(lambda: "Thank you. It is kept on this PC.")
        else:
            self.say("Not kept: it looks like a password, key or card number.")


class Screen(Page):
    name = "Screen"
    SCOPES = {"SCREEN OFF": "Nothing is shared.", "WINDOW CONTEXT": "Current window is shared.",
              "APP CONTEXT": "Current application is shared.", "FULL DESKTOP": "The whole desktop is shared."}

    def build(self):
        frame, box = card("Looking at your screen", "What to share is chosen under Screen & privacy. "
                                                    "Pictures are never saved by this.")
        self.summary = label("", "hint")
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.hold = push("Pause", self.pause)
        self.buttons(box, self.hold)
        self.looks = self.listing(box, "Recent looks at the screen", 130)
        self.forget = push("Clear this list", self.clear)
        self.buttons(box, self.forget)
        self.box.addWidget(frame)
        frame, box = card("Notes about apps", "Kept only after you allowed each one.")
        self.kept = self.listing(box, "Notes about apps", 120)
        self.drop = push("Remove", self.remove, "danger")
        self.buttons(box, self.drop)
        self.box.addWidget(frame)
        frame, box = card("AI use today", "Counts for background work and typed replies, not live voice. "
                                          "Your provider's page has the bill.")
        self.used = self.listing(box, "AI use today", 90)
        self.box.addWidget(frame)

    def engine(self):
        from core.agent_runtime import get_runtime
        return get_runtime().screen

    def refresh(self):
        from datetime import datetime

        from core.knowledge import screen_notes
        from core.providers import usage
        screen = self.engine()
        self.summary.setText(("Paused: nothing is looked at. " if screen.paused else "") +
                             self.SCOPES[screen.scope.value])
        self.hold.setText("Resume" if screen.paused else "Pause")
        _items(self.looks, [(str(e["at"]), f"{datetime.fromtimestamp(e['at']):%H:%M:%S}  {e['app'] or 'unknown'}: "
                             + ("picture and controls" if e["picture"] else "controls")
                             + (f" (refused: {e['refused']})" if e["refused"] else ""))
                            for e in reversed(screen.history)], "Nothing has been looked at since the app started.")
        _items(self.kept, [(n["id"], f"{n['app']}: {n['note']}") for n in screen_notes.notes()],
               "No notes are kept.")
        _items(self.used, [(name, f"{name}: {row['requests']} requests, {row['failures']} failed, "
                                  f"{row['input']} tokens in, {row['output']} out"
                                  + (f", {row['uncounted']} without a count" if row["uncounted"] else ""))
                           for name, row in usage.today().items()], "Nothing yet today.")

    def pause(self):
        screen = self.engine()
        screen.pause(not screen.paused)
        self.refresh()

    def clear(self):
        self.engine().history.clear()
        self.refresh()

    def remove(self):
        from core.knowledge import screen_notes
        key = _chosen(self.kept)
        if key and self.sure(self.drop, key):
            self.do(lambda: "Removed." if screen_notes.remove(key) else "Not found.")


class Research(Page):
    name = "Research"

    def build(self):
        frame, box = card("New research", "Web sources are read and compared. It runs in the background.")
        self.question = self.entry("What should be researched?")
        self.question.returnPressed.connect(self.start)
        box.addLayout(row(self.question, push("Research", self.start, "primary")))
        self.box.addWidget(frame)
        frame, box = card("Reports")
        self.list = self.listing(box, "Saved reports")
        self.list.currentItemChanged.connect(lambda *_: self.show_report())
        self.buttons(box, push("Save as PDF", lambda: self.export("pdf")),
                     push("Save as Markdown", lambda: self.export("md")))
        self.view = self.reader(box, "Report")
        self.box.addWidget(frame)

    def refresh(self):
        from core.research import history
        _items(self.list, [(e["id"], f"{e['date'][:10]}  {e['question']}") for e in history.entries()[:50]],
               "No research yet. Ask a question above.")

    def show_report(self):
        from core.research import history
        key = _chosen(self.list)
        self.view.setPlainText((history.find(key) or {}).get("report", "") if key else "")

    def start(self):
        from actions import research
        self.do(lambda: research.handle({"action": "start", "question": self.question.text()}))

    def export(self, form):
        from actions import research
        key = _chosen(self.list)
        if key:
            self.do(lambda: research.handle({"action": "export", "report": key, "format": form}))
        else:
            self.say("Choose a report first.")


class Code(Page):
    name = "Code"

    def build(self):
        frame, box = card("Projects", "The selected project is the one the assistant works on.")
        self.list = self.listing(box, "Projects")
        self.remove = push("Forget project", self.forget, "danger")
        self.buttons(box, push("Add a folder…", self.add), push("Use", self.use), self.remove)
        self.box.addWidget(frame)
        frame, box = card("Work on the current project",
                          "A change is shown to you before it is written, and again before tests run.")
        self.task = self.entry("Describe a change to make")
        box.addLayout(row(self.task, push("Plan the change", lambda: self.run("task", self.task.text()), "primary")))
        self.buttons(box, push("Overview", lambda: self.run("inspect")), push("Changes", lambda: self.run("git_diff")),
                     push("Dependencies", lambda: self.run("dependencies")))
        self.view = self.reader(box, "What was found")
        self.box.addWidget(frame)

    def refresh(self):
        from core.knowledge import projects
        current = (projects.current() or {}).get("name", "")
        _items(self.list, [(p["name"], f"{p['name']}{'  (current)' if p['name'] == current else ''}  {p['folder']}")
                           for p in projects.all_projects()], "No projects yet. Add a folder.")

    def add(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose the project's folder")
        if folder:
            from core.knowledge import projects
            self.do(lambda: f"Added {projects.add('', folder)['name']}.")

    def use(self):
        from core.knowledge import projects
        name = _chosen(self.list)
        if name:
            self.do(lambda: f"Now working on {projects.use(name)['name']}.")

    def forget(self):
        from core.knowledge import projects
        name = _chosen(self.list)
        if name and self.sure(self.remove, name):
            self.do(lambda: f"Forgot {name}; its files are untouched." if projects.remove(name) else "Not found.")

    def run(self, action, text=""):
        from actions import coding

        def work():
            answer = coding.handle({"action": action, "text": text})
            self.view.setPlainText(str(answer))
            return ""
        self.do(work)


class Documents(Page):
    name = "Documents"

    def build(self):
        frame, box = card("Your documents", "Only documents you add or name are read.")
        self.list = self.listing(box, "Documents")
        self.remove = push("Take off the list", self.forget)
        self.buttons(box, push("Add a file…", self.add), self.remove)
        self.question = self.entry("Ask about the selected document")
        self.question.returnPressed.connect(self.ask)
        box.addLayout(row(self.question, push("Ask", self.ask, "primary")))
        self.buttons(box, push("Summarize", lambda: self.background("summarize", "Summary")),
                     push("Show tables", lambda: self.background("tables", "Tables")),
                     push("Read", lambda: self.background("read", "Contents")))
        self.view = self.reader(box, "Answer")
        self.box.addWidget(frame)
        self._job = ""

    def refresh(self):
        from core.documents import library
        _items(self.list, [(e["path"], e["path"]) for e in library.entries()], "No documents yet. Add a file.")
        job = jobs.get_manager().get(self._job) if self._job else None
        if job and job.state in jobs.ENDED:
            self.view.setPlainText(job.result or (job.error or {}).get("message", ""))
            self._job = ""
            self.say("")

    def add(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a document")
        if path:
            from actions import documents
            self.do(lambda: documents.handle({"action": "add", "file": path}))

    def forget(self):
        from core.documents import library
        path = _chosen(self.list)
        if path:
            self.do(lambda: "Removed from the list; the file is still there." if library.remove(path) else "")

    def ask(self):
        if self.question.text().strip():
            self.background("ask", "Answer", query=self.question.text().strip())

    def background(self, action, title, **more):
        from actions import documents
        path = _chosen(self.list)
        if not path:
            self.say("Choose a document first.")
            return

        def work(job):
            return str(documents.handle({"action": action, "file": path, **more}))

        try:
            self._job = jobs.get_manager().start("document", f"{title}: {path[-60:]}", work).id
        except jobs.JobError as error:
            self.say(error)
            return
        self.say("Working on it…")


class Workflows(Page):
    name = "Workflows"

    def build(self):
        frame, box = card("Saved workflows", "Schedules run only while the app is open.")
        self.list = self.listing(box, "Saved workflows")
        self.list.currentItemChanged.connect(lambda *_: self.show_one())
        self.remove = push("Delete", self.delete, "danger")
        self.buttons(box, push("Run", self.run, "primary"), push("Pause", lambda: self.act("pause")),
                     push("Resume", lambda: self.act("resume")), self.remove)
        self.topic = self.entry("Topic, for workflows that ask for one")
        box.addWidget(self.topic)
        self.time = self.entry("Time as HH:MM")
        box.addLayout(row(self.time, push("Run every day", lambda: self.schedule("day")),
                          push("Every weekday", lambda: self.schedule("weekday")),
                          push("No schedule", lambda: self.schedule(""))))
        self.view = self.reader(box, "Steps and history")
        self.buttons(box, push("Export", self.export), push("Import a file", self.import_one))
        self.box.addWidget(frame)
        frame, box = card("Ready-made", "Add one, then run or schedule it.")
        self.templates = self.listing(box, "Ready-made workflows")
        self.buttons(box, push("Add", self.add))
        self.box.addWidget(frame)

    def refresh(self):
        from actions.workflows import _when
        from core.workflows import store
        from core.workflows.templates import TEMPLATES
        _items(self.list, [(w["name"], f"{w['name']} — {i18n.tr(_when(w))}") for w in store.all_workflows()],
               "None saved. Add a ready-made one below.")
        _items(self.templates, [(n, f"{n} — {i18n.tr(t['description'])}") for n, t in TEMPLATES.items()], "")

    def show_one(self):
        from actions.workflows import handle
        name = _chosen(self.list)
        self.view.setPlainText(f"{handle({'action': 'show', 'name': name})}\n\n"
                               f"{handle({'action': 'history', 'name': name})}" if name else "")

    def act(self, action, **more):
        from actions.workflows import handle
        name = _chosen(self.list)
        if name:
            self.do(lambda: handle({"action": action, "name": name, **more}))
        else:
            self.say("Choose a workflow first.")

    def run(self):
        self.act("run", topic=self.topic.text().strip())

    def delete(self):
        name = _chosen(self.list)
        if name and self.sure(self.remove, name):
            self.act("delete")

    def schedule(self, every):
        from actions.workflows import handle
        from core.workflows import store
        name = _chosen(self.list)
        if not name:
            self.say("Choose a workflow first.")
        elif not every:
            self.do(lambda: store.set_fields(name, schedule=None) or f"{name} runs only when asked.")
        else:
            self.do(lambda: handle({"action": "save", "name": name, "every": every, "at": self.time.text().strip(),
                                    "topic": self.topic.text().strip()}))

    def export(self):
        self.act("export")

    def import_one(self):
        from actions.workflows import handle
        path, _ = QFileDialog.getOpenFileName(self, "Import a workflow", "", "Workflow (*.json)")
        if path:
            self.do(lambda: handle({"action": "import", "file": path}))

    def add(self):
        from actions.workflows import handle
        name = _chosen(self.templates)
        if name:
            self.do(lambda: handle({"action": "save", "template": name}))


class Team(Page):
    name = "Team"

    def build(self):
        frame, box = card("Specialist agents", "What each one may do. A plan that asks for more is not run.")
        self.list = self.listing(box, "Agents", 260)
        self.list.currentItemChanged.connect(lambda *_: self.show_one())
        self.view = self.reader(box, "Permissions of the chosen agent")
        self.box.addWidget(frame)

    def refresh(self):
        from core.agents import registry
        _items(self.list, [(a.name, f"{a.name} — {i18n.tr(a.does)}") for a in registry.AGENTS.values()], "")

    def show_one(self):
        from core.agents import registry
        agent = registry.AGENTS.get(_chosen(self.list))
        self.view.setPlainText("\n".join(f"{tool}: {', '.join(sorted(ops)) if ops else 'as the tool allows'}"
                                         for tool, ops in agent.tools.items()) if agent else "")


class Decisions(Page):
    name = "Decisions"

    def build(self):
        frame, box = card("Choices and what you decided", "Ask the assistant to compare options to add one.")
        self.list = self.listing(box, "Decisions")
        self.list.currentItemChanged.connect(lambda *_: self.show_one())
        self.view = self.reader(box, "Options, facts and recommendation")
        self.option = self.entry("The option you chose")
        self.remove = push("Delete", self.delete, "danger")
        box.addLayout(row(self.option, push("Record my choice", self.choose, "primary"), self.remove))
        self.box.addWidget(frame)

    def refresh(self):
        from core import decisions
        _items(self.list, [(d["id"], f"{d['at'][:10]}  {d['question']}") for d in decisions.history()],
               "No decisions yet.")

    def show_one(self):
        from core import decisions
        key = _chosen(self.list)
        self.view.setPlainText(decisions.describe(decisions.find(key)) if key else "")

    def choose(self):
        from actions.decisions import handle
        key, option = _chosen(self.list), self.option.text().strip()
        if not key or not option:
            self.say("Pick a decision and type the option.")
            return
        self.do(lambda: handle({"action": "choose", "id": key, "option": option}))
        self.show_one()

    def delete(self):
        from actions.decisions import handle
        key = _chosen(self.list)
        if key and self.sure(self.remove, key):
            self.do(lambda: handle({"action": "remove", "id": key}))


class Memory(Page):
    name = "Memory"

    def build(self):
        frame, box = card("What the assistant knows about you", "Facts it saved, to check, correct or delete.")
        self.buttons(box, push("Open saved facts", self.workspace.open_memory, "primary"))
        self.box.addWidget(frame)
        frame, box = card("Notes on past conversations", "A short summary of each, never the words themselves.")
        self.list = self.listing(box, "Conversation notes", 200)
        self.remove = push("Delete note", self.forget, "danger")
        self.buttons(box, self.remove)
        self.box.addWidget(frame)

    def refresh(self):
        from core.knowledge import conversations
        _items(self.list, [(n["id"], f"{n['date']}  {n['project'] + ': ' if n['project'] else ''}{n['summary']}")
                           for n in conversations.all_notes()], "No notes yet.")

    def forget(self):
        from core.knowledge import conversations
        key = _chosen(self.list)
        if key and self.sure(self.remove, key):
            self.do(lambda: "Deleted." if conversations.remove(key) else "Not found.")


class Permissions(Page):
    name = "Permissions"

    def build(self):
        from core.agents import registry
        frame, box = card("What needs your yes")
        box.addWidget(label("Deleting, sending, running programs, writing code, Git commits and pushes, and anything "
                            "not on the safe list put a question on screen. Only its button allows it; nothing you "
                            "say and nothing a page or file says can.", "hint"))
        self.box.addWidget(frame)
        frame, box = card("What each agent may use")
        view = self.reader(box, "Agents and their tools")
        view.setPlainText(registry.describe().replace(". Tools: ", ".\n    "))
        view.setMinimumHeight(320)
        self.box.addWidget(frame)


class Privacy(Page):
    name = "Privacy"

    def build(self):
        from core import backups
        frame, box = card("Right now", "What can be seen, what is kept and where.")
        self.state = self.reader(box, "Privacy state")
        self.notes = Switch("Keep conversation notes", "A short summary after a conversation. Off keeps none.")
        self.notes.toggled.connect(self.keep_notes)
        box.addWidget(self.notes)
        controls = [push("Screen && privacy", self.workspace.open_screen), push("Audio devices", self.workspace.open_audio),
                    push("Saved facts", self.workspace.open_memory)]
        self.buttons(box, *controls)
        self.box.addWidget(frame)
        frame, box = card("Permission history", "Questions the app asked and how they were answered.")
        self.history = self.reader(box, "Permission history")
        self.box.addWidget(frame)
        frame, box = card("Backups", "Encrypted for your Windows account, with your settings but never your keys. "
                                     "A scheduled one is made while the app is open; the last seven are kept.")
        self.every = Dropdown()
        self.every.setAccessibleName("Scheduled backup")
        self.every.addItems(list(backups.EVERY))
        self.every.currentTextChanged.connect(lambda value: self.do(lambda: backups.set_every(value) or ""))
        box.addLayout(row(label("Back up every"), self.every, push("Back up now", self.backup, "primary")))
        self.restore = push("Restore", self.bring_back, "danger")
        self.buttons(box, push("Choose a backup to look at", self.look), self.restore)
        self.preview = self.reader(box, "What the backup holds")
        self.box.addWidget(frame)
        self.chosen = ""

    def refresh(self):
        from core import backups, privacy_report
        from memory.config_manager import get_keep_conversation_notes
        try:
            self.state.setPlainText(privacy_report.state())
            self.history.setPlainText("\n".join(privacy_report.permission_history()) or "Nothing has been asked yet.")
            self.notes.blockSignals(True)
            self.notes.setChecked(get_keep_conversation_notes())
            self.notes._knob = float(self.notes.isChecked())
            self.notes.blockSignals(False)
            self.every.blockSignals(True)
            self.every.setCurrentText(backups.every())
            self.every.blockSignals(False)
            self.restore.setEnabled(bool(self.chosen))
        except Exception as error:  # a damaged file must not take the window down
            self.say(f"That could not be read: {error}")

    def keep_notes(self, on):
        from memory.config_manager import _patch_config
        self.do(lambda: _patch_config(keep_conversation_notes=on) or "")

    def backup(self):
        from core import backups
        self.do(lambda: f"Backup saved and checked: {backups.make()}")

    def look(self):
        from core import backups, data_control
        path, _ = QFileDialog.getOpenFileName(self, "Choose a backup", str(backups.FOLDER),
                                              f"Backup (*{data_control.BACKUP_SUFFIX})")
        if not path:
            return
        self.chosen = ""

        def work():
            self.preview.setPlainText(backups.preview(path))
            self.chosen = path
            return "Nothing has been changed."

        self.do(work)

    def bring_back(self):
        from core import backups, data_control
        path = self.chosen

        def work():
            data = data_control.read_backup(path)
            backups.make()  # what is there now, in case this was the wrong one
            return data_control.restore(data) + " What was there before is in a new backup."

        if path and self.sure(self.restore, path):
            self.do(work)


class About(Page):
    name = "About"

    def build(self):
        self.answered.connect(self._arrived)
        frame, box = card(version.PRODUCT, version.TAGLINE)
        self.details = self.reader(box, "Version and files")
        self.box.addWidget(frame)
        frame, box = card("Updates", "Looked for only when you press the button. Installing backs up your data "
                                     "first and keeps it.")
        self.find = push("Check for updates", self.look, "primary")
        self.install = push("Download and install", self.put_on)
        self.install.setEnabled(False)
        self.buttons(box, self.find, self.install)
        self.notes = self.reader(box, "Release notes")
        self.box.addWidget(frame)
        self.release = None

    def refresh(self):
        from core.paths import USER_DATA_DIR
        self.details.setPlainText(f"{version.PRODUCT}\nVersion {version.VERSION}\nData folder: {USER_DATA_DIR}\n"
                                  "MIT License. Source: github.com/suragms/assistant-worker-ai\n"
                                  "Beta: see Known issues in the release notes.")

    def _later(self, work, done, wait):
        """Network work off the window's thread; `wait` is for tests."""
        def run():
            try:
                self.answered.emit(done, work(), "")
            except update.UpdateError as error:
                self.answered.emit(done, None, str(error))

        thread = threading.Thread(target=run, daemon=True, name="update")
        thread.start()
        if wait:
            thread.join()
            QApplication.processEvents()

    answered = pyqtSignal(object, object, str)

    def _arrived(self, done, value, problem):
        self.find.setEnabled(True)
        if problem:
            self.say(problem)
            self.install.setEnabled(self.release is not None)
        else:
            done(value)

    def look(self, checked=False, wait=False):
        self.release = None
        self.install.setEnabled(False)
        self.find.setEnabled(False)
        self.say("Asking GitHub for releases…")
        self._later(lambda: update.check(), self._found, wait)

    def _found(self, release):
        self.release = release
        self.install.setEnabled(release is not None)
        if release is None:
            self.notes.setPlainText("")
            self.say("You have the newest version.")
            return
        self.notes.setPlainText(f"Version {release.version}\n{release.page}\n\n{release.notes}")
        self.say("A newer version is available. Read what changed before installing.")

    def put_on(self, checked=False, wait=False):
        release = self.release
        if release is None or not self.sure(self.install, release.version):
            return
        self.install.setEnabled(False)
        self.say("Downloading and checking the installer…")
        self._later(lambda: update.install(update.download(release)) or True,
                    lambda _: self.say("The installer is open. Follow it; close this app if it asks."), wait)


class Settings(Page):
    name = "Settings"

    def only(self, title: str) -> None:
        """Show one of the cards, for a screen that is about that alone."""
        for name, frame in self.cards.items():
            frame.setVisible(name == title)

    CHOICES = (
        ("voice_barge_in", "Stop talking when I speak",
         "Interrupt the spoken answer by talking. Works best with headphones or a quiet room."),
        ("learn_habits", "Notice steps I repeat", "Only tool names are recorded, to offer saving a workflow."),
        ("semantic_search", "Search my notes by meaning",
         "Sends the text of notes to your AI provider to compare them. Off keeps search on this PC."),
    )

    def build(self):
        frame, box = card("Assistant")
        self.cards = {"Assistant": frame}
        self.switches = {}
        for key, title, hint in self.CHOICES:
            switch = Switch(title, hint)
            switch.toggled.connect(lambda on, key=key: self.save(key, on))
            box.addWidget(switch)
            self.switches[key] = switch
        self.box.addWidget(frame)
        frame, box = card("Notifications", "Shown on screen. They never do anything by themselves.")
        self.cards["Notifications"] = frame
        self.notify = Switch("Show notifications", "Events about to start, tasks due and work that failed.")
        self.notify.toggled.connect(lambda on: self.do(lambda: (notifications.configure(enabled=on), "")[1]))
        box.addWidget(self.notify)
        self.watch = Switch("Watch connected accounts", "Every ten minutes, look for important mail and meetings "
                                                        "about to start. This reads from the connected services.")
        self.watch.toggled.connect(lambda on: self.do(lambda: (notifications.configure(watch_accounts=on), "")[1]))
        box.addWidget(self.watch)
        self.kinds = {}
        for kind, what in notifications.KINDS.items():
            switch = Switch(what, "")
            switch.toggled.connect(lambda on, kind=kind: self.do(
                lambda: (notifications.configure(kind=kind, on=on), "")[1]))
            box.addWidget(switch)
            self.kinds[kind] = switch
        self.quiet_start, self.quiet_end = self.entry("Quiet from, HH:MM"), self.entry("Until, HH:MM")
        box.addLayout(row(self.quiet_start, self.quiet_end, push("Save quiet hours", self.save_quiet)))
        self.box.addWidget(frame)
        frame, box = card("AI provider", "Which service answers, its model and key.")
        self.cards["AI provider"] = frame
        self.buttons(box, push("Choose AI provider", self.workspace.open_provider, "primary"))
        self.box.addWidget(frame)
        frame, box = card("Setup guide", "The first-start steps, any time.")
        self.cards["Setup guide"] = frame
        self.buttons(box, push("Open the setup guide", self.workspace.open_guide))
        self.box.addWidget(frame)

    def refresh(self):
        from memory.config_manager import load_api_keys
        config, options = load_api_keys(), notifications.settings()
        for key, switch in self.switches.items():
            self._set(switch, bool(config.get(key)))
        self._set(self.notify, options["enabled"])
        self._set(self.watch, options["watch_accounts"])
        for kind, switch in self.kinds.items():
            self._set(switch, kind not in options["muted"])
        for edit, key in ((self.quiet_start, "quiet_start"), (self.quiet_end, "quiet_end")):
            if not edit.hasFocus():
                edit.setText(options[key])

    def _set(self, switch, on):
        switch.blockSignals(True)
        switch.setChecked(on)
        switch._knob = float(on)
        switch.blockSignals(False)
        switch.update()

    def save(self, key, on):
        from memory.config_manager import _patch_config
        self.do(lambda: _patch_config(**{key: on}) or "")

    def save_quiet(self):
        self.do(lambda: notifications.configure(quiet_start=self.quiet_start.text(),
                                                quiet_end=self.quiet_end.text()) and "Saved.")


Today, Services, System = workspace_accounts.pages()
class Health(Page):
    name = "Health"

    def build(self):
        frame, box = card("Health", "What works, what does not and what to do. Checking changes nothing.")
        self.repair = push("Repair data files", self.recover)
        self.buttons(box, push("Check now", self.check, "primary"), self.repair)
        self.checks = self.reader(box, "Health checks")
        self.box.addWidget(frame)
        frame, box = card("Explain an error", "Paste the message or stack trace. Nothing is sent or changed.")
        self.error = QPlainTextEdit()
        self.error.setAccessibleName("Error message or stack trace")
        self.error.setMinimumHeight(90)
        box.addWidget(self.error)
        self.buttons(box, push("Explain", self.analyse), push("Errors in the app's log", self.log))
        self.found = self.reader(box, "Analysis")
        self.box.addWidget(frame)
        frame, box = card("Improvement", "Found by counting recorded runs. A change needs your yes and can be undone.")
        self.report = self.reader(box, "Recurring failures and slow steps")
        self.proposals = self.listing(box, "Workflows with a proposed or earlier version", 90)
        self.applying = push("Apply change", self.apply)
        self.undoing = push("Roll back", self.back)
        self.buttons(box, self.applying, self.undoing)
        self.box.addWidget(frame)
        frame, box = card("What agents did", "Names, outcomes and times. Not what was asked.")
        self.query = self.entry("Search, for example: failed research")
        self.query.returnPressed.connect(self.refresh)
        box.addWidget(self.query)
        self.history = self.reader(box, "Agent history")
        self.usage = label("", "hint")
        box.addWidget(self.usage)
        self.box.addWidget(frame)

    def refresh(self):
        from core import improve, observe
        from core.providers import usage
        from core.workflows import store
        try:
            self.report.setPlainText(improve.report())
            proposed = {p["workflow"] for p in improve.proposals()}
            _items(self.proposals, [(w["name"], w["name"] + (": a change is proposed" if w["name"] in proposed
                                                             else ": has an earlier version"))
                                    for w in store.all_workflows()
                                    if w["name"] in proposed or improve.changed(w["name"])], "Nothing is proposed.")
            self.history.setPlainText(observe.describe(self.query.text(), 100))
            self.usage.setText("AI requests today — " + usage.describe().replace("\n", "; "))
        except Exception as error:  # a damaged file must not take the window down
            self.say(f"That could not be read: {error}")

    def check(self):
        from core import health
        self.do(lambda: self.checks.setPlainText(health.describe()))

    def recover(self):
        from core import health
        if self.sure(self.repair, "repair"):
            self.do(lambda: " ".join(health.recover()))

    def analyse(self):
        from core import debugger
        self.do(lambda: self.found.setPlainText(debugger.report(debugger.analyse(self.error.toPlainText()))))

    def log(self):
        from actions.engineering import handle
        self.do(lambda: self.found.setPlainText(str(handle({"action": "app_log"}))))

    def apply(self):
        from core import improve
        name = _chosen(self.proposals)
        if name and self.sure(self.applying, name):
            self.do(lambda: improve.apply(name))

    def back(self):
        from core import improve
        name = _chosen(self.proposals)
        if name and self.sure(self.undoing, name):
            self.do(lambda: improve.rollback(name))


PAGES = (Today, Overview, Services, Activity, Intelligence, Screen, Research, Code, Documents, Workflows, Team, Decisions, Memory, System, Health, Permissions, Privacy, Settings, About)


class Workspace(Dialog):
    def __init__(self, parent=None, open_memory=lambda: None, open_provider=lambda: None,
                 open_screen=lambda: None, open_audio=lambda: None):
        super().__init__(parent)
        self.setWindowTitle("Workspace")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(sheet() + _extra_sheet())
        self.open_memory, self.open_provider = open_memory, open_provider
        self.open_screen, self.open_audio = open_screen, open_audio
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setAccessibleName("Areas")
        self.nav.setFixedWidth(160)
        self.stack = QStackedWidget()
        self.pages = [page(self) for page in PAGES]
        for page in self.pages:
            self.nav.addItem(page.name)
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self._show)
        layout.addWidget(self.nav)
        right = QVBoxLayout()
        right.setSpacing(0)
        self.question = QWidget()  # the on-screen question is in the main window, which this one may cover
        notice = QHBoxLayout(self.question)
        notice.setContentsMargins(24, 10, 24, 0)
        self.asked = label("", "error")
        notice.addWidget(self.asked, 1)
        notice.addWidget(push("Show the question", self.show_question, "primary"))
        self.question.hide()
        right.addWidget(self.question)
        right.addWidget(self.stack, 1)
        layout.addLayout(right, 1)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.clock.start(1000)
        self.nav.setCurrentRow(0)
        available = self.screen().availableGeometry() if self.screen() else None
        self.resize(min(900, available.width() - 48) if available else 900,
                    min(680, available.height() - 48) if available else 680)

    def _show(self, number):
        self.stack.setCurrentIndex(number)
        self.pages[number].refresh()

    def open_guide(self):
        from widgets.setup_guide import SetupGuide
        SetupGuide(self, open_provider=self.open_provider, open_screen=self.open_screen,
                   open_audio=self.open_audio).show()

    def show_question(self):
        window = self.parentWidget()
        if window is not None:
            window.showNormal()
            window.raise_()
            window.activateWindow()

    def _tick(self):
        title = confirm.pending_title()
        self.question.setVisible(bool(title))
        if title:
            self.asked.setText(f"Waiting for your answer: {readable(title)}")
        page = self.stack.currentWidget()
        if isinstance(page, (Activity, Documents)):  # what can change on its own
            page.refresh()


def open_workspace(window) -> Workspace:
    """One workspace for the app; a second request brings it forward."""
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, Workspace) and widget.isVisible():
            widget.raise_()
            widget.activateWindow()
            return widget
    workspace = Workspace(window, open_memory=window._open_memory_panel, open_provider=window._open_provider,
                          open_screen=window._agent_controls.settings, open_audio=window._open_audio_devices)
    workspace.show()
    return workspace
