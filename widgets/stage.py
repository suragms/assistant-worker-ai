"""The stage of the main window: the lit line and what belongs to it.

Nothing said yet: the orb on a line that crosses the window, a greeting and a few things to
try. From the first word on the line lies under the conversation, as the edge between what
was said and what comes next, and shows the state of the voice or of the running task.
"""
from __future__ import annotations

import weakref
from datetime import datetime

from PyQt6.QtCore import QEasingCurve, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QWidget

from core import planner, routines
from theme import DISPLAY_FONT
from widgets import motion
from widgets.conversation_log import column_side
from widgets.horizon import Horizon, state_words
from widgets.icons import IconButton, PillButton
from widgets.lifetime import when_gone
from widgets.motion import between, part
from widgets.words import Words

_LARGE, _SMALL = 132, 38     # the orb at home and under a conversation
_STRIP, _TASK_ROW = 56, 26   # height of the line's own row, and of a task above it
_OPENING, _DOCKING = 900, 360


def greeting(name="", now=None):
    hour = (now or datetime.now()).hour
    time_of_day = "morning" if 4 <= hour < 12 else "afternoon" if 12 <= hour < 18 else "evening"
    return f"Good {time_of_day}, {name.strip()}." if name.strip() else f"Good {time_of_day}."


def outlook(now=None):
    """What is ahead, in one line: the next reminder and the open tasks."""
    now = now or datetime.now()
    ahead, tasks = planner.upcoming(now), len(planner.open_tasks())
    count = f"{tasks} open task{'s' if tasks != 1 else ''}"
    if ahead:
        when, item = ahead[0]
        return f"Next: {item['message']}, {planner.say_when(when, now)}." + (f" You have {count}." if tasks else "")
    return f"You have {count}." if tasks else "What should we do first?"


class Stage(QWidget):
    """`body` holds the conversation; it is shown from the first word on."""

    chosen = pyqtSignal(str, bool)  # an idea in words, and whether it is complete or only a beginning
    went_down = pyqtSignal()        # the line lies under a conversation from now on
    _planned = pyqtSignal()         # the planner changed, on whichever thread

    def __init__(self, body, parent=None):
        super().__init__(parent)
        self.body = body
        body.setParent(self)
        body.hide()
        self.line = Horizon(self)
        self.greeting = Words(self, 24, DISPLAY_FONT)
        self.outlook = Words(self, 12)
        self.state = Words(self)
        self.task = Words(self)
        self.task.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)  # it has a tooltip
        self.ideas = []
        self._offered: list = []
        self.pause = IconButton("pause", "Pause", size=34, parent=self)
        self.stop = IconButton("stop", "Stop", size=34, kind="danger", parent=self)
        self.name = ""
        self._task, self._busy = None, False
        self._opened, self._down = 0.0, 0.0  # how far the opening is, and how far the line has gone down
        self._docked = self._started = False
        self._animation = None
        self._planned.connect(self.refresh)
        own = weakref.ref(self)

        def changed():
            stage = own()
            if stage is not None:
                stage._planned.emit()
        planner.subscribe(changed)
        when_gone(self, planner.unsubscribe, changed)
        self.refresh()
        self.show_state("IDLE")

    # ── What it says ─────────────────────────────────────────────────────────

    def refresh(self):
        """Greeting, outlook and ideas for this moment. Under a conversation they are not needed."""
        if self._docked:
            return
        self.greeting.show_parts((greeting(self.name), "TEXT", False))
        self.outlook.show_parts((outlook(), "TEXT_DIM", False))
        ideas = [("What's my day?", "What's my day?", True), ("Remind me to…", "Remind me to ", False),
                 ("Open an app…", "Open ", False)]
        ideas += [(f"Run {name}", f"Run routine {name}", True) for name in sorted(routines.load())[:1]]
        if self._offered != (offered := [text for text, _, _ in ideas]):
            self._offered = offered
            for idea in self.ideas:
                idea.hide()
                idea.deleteLater()
            self.ideas = [PillButton(text, lambda words=words, whole=whole: self.chosen.emit(words, whole), parent=self)
                          for text, words, whole in ideas]
        self._arrange()

    def show_state(self, state, words="", busy=False):
        """`busy`: there is something the user may want to stop."""
        self.line.set_state(state)
        state = self.line.state()
        self._busy = busy
        self.state.show_parts((words or state_words(state), "RED" if state in ("ERROR", "MUTED") else "TEXT_MED", False),
                              most=1)
        self._arrange()

    def show_task(self, task):
        """`task` is a dict with words, step, total and paused, or None when nothing is being done."""
        self._task = task
        words = ""
        if task:
            words = f"Step {task['step']} of {task['total']}: {task['words']}" if task["total"] else task["words"]
            if task["paused"]:
                words = f"Paused. {words}"
            self.pause.show_as(*(("play", "Continue", "warm") if task["paused"] else ("pause", "Pause", "plain")))
        self.task.show_parts((words.replace("\n", " "), "TEXT", False), most=1)
        self.task.setToolTip(words)
        self.line.set_progress(task["step"] if task else 0, task["total"] if task else 0)
        self.line.set_held(bool(task and task["paused"]))
        self._arrange()

    # ── Coming in and going down ─────────────────────────────────────────────

    def docked(self):
        return self._docked

    def strip(self):
        """Height at the lower end that belongs to the line and a task, under a conversation."""
        return _STRIP + _TASK_ROW if self._docked else 0

    def paintEvent(self, _event):
        """The opening waits for the first moment that something of it can be seen."""
        if not self._started:
            self._started = True
            QTimer.singleShot(0, self.open)

    def hold(self):
        """Something else comes first; the opening waits for `open`."""
        self._started = True

    def open(self):
        """The launch: the line draws itself, the orb lights, then the words settle."""
        self._started = True
        if not self._docked and not self._opened:
            self._play(_OPENING, lambda value: setattr(self, "_opened", value), linear=True)

    def dock(self):
        """The first words are here: the line goes down and the conversation takes its place."""
        if self._docked:
            return
        self._docked = self._started = True
        self._opened = 1.0
        self.body.show()
        self.body.lower()
        self._play(_DOCKING, lambda value: setattr(self, "_down", value))
        self.went_down.emit()

    def _play(self, milliseconds, move, linear=False):
        def step(value):
            move(value)
            self._arrange()

        def done():
            self._animation = None
        motion.stop(self._animation)
        self._animation = None
        if self.isVisible():
            self._animation = motion.animate(self, milliseconds, step, done, linear)
        else:
            step(1.0)

    # ── Layout ───────────────────────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _idea_places(self, width):
        """[(idea, x, y)] in rows from the left, and the height they need."""
        places, x, y = [], 0, 0
        for idea in self.ideas:
            wide = min(width, idea.sizeHint().width())
            if x and x + wide > width:
                x, y = 0, y + 42
            places.append((idea, x, y, wide))
            x += wide + 8
        return places, y + 34

    def _arrange(self):
        """Put everything where it belongs for how far the opening and the way down are."""
        wide, tall, down = self.width(), self.height(), self._down
        side = column_side(wide)
        column, right = wide - 2 * side, wide - side
        strip = _STRIP + (_TASK_ROW if self._task else 0)

        # Home: orb, greeting, outlook and ideas as one group, a little above the middle.
        words = self.greeting.tall(column) + 4 + self.outlook.tall(column)
        places, ideas = self._idea_places(column)
        large = max(64, min(_LARGE, round(tall * .29)))
        group = large + 14 + words + 22 + ideas
        crowded = group > tall - 8
        if crowded:
            group -= 22 + ideas
        top = max(0, (tall - group) * .45)

        # The line, from its place at home to its place under the conversation.
        size = between(large, _SMALL, down)
        middle = between(top + large / 2, tall - _STRIP / 2, down)
        high = between(large + 12, _STRIP, down)
        self.line.setGeometry(0, round(middle - high / 2), wide, round(high))
        orb_left = side - size * .13  # the glass itself lines up with the words, not its glow

        easing = QEasingCurve(QEasingCurve.Type.OutCubic)
        def seen(start, end):
            return easing.valueForProgress(part(self._opened, start, end))
        leaving = 1 - part(down, 0, .45)

        edge = float(right)  # what stands at the right end of the line, from the outside in
        for control, wanted in ((self.stop, self._busy or self._task is not None), (self.pause, self._task is not None)):
            control.setVisible(wanted and self._docked)
            if wanted:
                edge -= control.width()
                control.move(round(edge), round(middle - control.height() / 2))
                control.set_presence(part(down, .6, 1))
                edge -= 6
        state_wide = min(self.state.wide(), column)
        state_tall = self.state.tall(state_wide)
        state_left = between(right - state_wide, edge - 4 - state_wide if edge < right else right - state_wide, down)
        self.state.setGeometry(round(state_left), round(middle - state_tall / 2 - between(26, 0, down)),
                               state_wide, state_tall)
        self.state.set_presence(seen(.4, .75) if not (self._task and self._docked) else 0)
        end = edge - 10 if self._task else state_left - 16
        start = orb_left + size / 2 if side < 80 else 0  # a stub of line beside the orb looks like a mistake
        self.line.set_layout(size, orb_left, between(0, start, down), between(wide, end, down))
        self.line.set_reach(seen(0, .58))
        self.line.set_orb_presence(seen(0, .4))

        y = round(top + large + 14)
        for text, start_at, gap in ((self.greeting, .27, 4), (self.outlook, .38, 22)):
            height = text.tall(column)
            text.setGeometry(side, y, column, height)
            text.set_presence(seen(start_at, start_at + .35) * leaving)
            y += height + gap
        for number, (idea, x, row, width) in enumerate(places):
            idea.setGeometry(side + x, y + row, width, 34)
            idea.set_presence(0 if crowded else seen(.46 + .06 * number, .82 + .06 * number) * leaving)

        self.task.setGeometry(side, round(tall - strip + 6), column, _TASK_ROW)
        self.task.set_presence(down if self._task else 0)
        if self._docked:
            self.body.setGeometry(0, 0, wide, max(0, tall - strip))
