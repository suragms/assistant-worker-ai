"""The live bar: the assistant's voice, words and controls above any other app.

One line of words, then the orb with its lit line and a few round buttons. It opens out
of the orb, shrinks back to it, remembers where it was put and never takes the keyboard.
Everything the assistant says, hears or wants to be allowed is written here, so the user
does not have to leave the app they are working in.
"""
from __future__ import annotations

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QPainter, QTextLayout, QTextOption
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

from core.screen_context import ScreenScope
from theme import C, TEXT_FONT
from widgets import motion
from widgets.horizon import Horizon, state_words
from widgets.icons import IconButton
from widgets.screens import hide_from_capture
from widgets.ui_kit import paint_card, push, sheet

WIDTH = 548          # of the open bar
_EDGE = 10           # room around the card for its shadow
_ORB, _DOT = 54, 64  # the orb, and the circle it sits in when the bar is shrunk
_SIDE = 16           # space between the card's edge and the words
_BUSY = {"THINKING", "UNDERSTANDING", "ACTING", "SPEAKING"}
_VISIT = 8000        # milliseconds the bar stays after a push-to-talk exchange
_DETAIL, _DETAIL_LINES = 420, 9  # how much of a permission question fits on the bar


def _between(a, b, amount):
    return a + (b - a) * amount


def _part(value, start, end):
    """How far `value` has come on its way from `start` to `end`, 0 … 1."""
    return max(0.0, min(1.0, (value - start) / (end - start)))


class Words(QWidget):
    """Plain text in one or more styles. Longer captions keep their newest lines in view."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._parts, self._most, self._presence = (), 3, 1.0
        self._laid_out = (None, [])

    def show_parts(self, *parts, most=3):
        """Each part is (text, palette colour, bold). Only the last `most` lines are shown."""
        if (parts, most) != (self._parts, self._most):
            self._parts, self._most = parts, most
            self._laid_out = (None, [])
            self.setAccessibleName("\n".join(text for text, _, _ in parts))
            self.update()

    def text(self):
        return self.accessibleName()

    def set_presence(self, presence):
        self._presence = presence
        self.setVisible(presence > 0)
        self.update()

    def _lines(self, width):
        """[(layout, line number, colour, height)] that fit the width."""
        if self._laid_out[0] == width:
            return self._laid_out[1]
        found = []
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        for text, colour, bold in self._parts:
            font = QFont(TEXT_FONT, 11, QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
            layout = QTextLayout(text.replace("\n", "\u2028"), font)
            layout.setTextOption(option)
            tall = QFontMetricsF(font).height() * 1.12
            layout.beginLayout()
            while (line := layout.createLine()).isValid():
                line.setLineWidth(max(40, width))
                line.setPosition(QPointF(0, 0))
                found.append((layout, layout.lineCount() - 1, colour, tall))
            layout.endLayout()
        self._laid_out = (width, found[-self._most:])
        return self._laid_out[1]

    def tall(self, width):
        return round(sum(height for _, _, _, height in self._lines(width)))

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setOpacity(self._presence)
            top = 0.0
            for layout, number, colour, height in self._lines(self.width()):
                painter.setPen(QColor(getattr(C, colour)))
                layout.lineAt(number).draw(painter, QPointF(0, top))
                top += height
        finally:
            painter.end()


class LiveBar(QWidget):
    """`controller` is the AgentControls that owns it; `preferences` opens the saved settings."""

    answered = pyqtSignal(bool)

    def __init__(self, controller, preferences):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.controller, self._preferences = controller, preferences
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)  # it is never the active window
        self.setWindowTitle("Assistant Worker live bar")
        self.setStyleSheet(sheet())
        self._reasons = set()   # why it is on screen: user, visit, sharing, away, question
        self.small = False      # only the orb is wanted
        self._tight = False     # the window has shrunk around the orb
        self._borrowed = False  # something passing opened it; afterwards it goes back to the orb
        self._leaving = False
        self._open = 1.0        # 0 only the orb … 1 the whole bar
        self._arrived = 1.0     # 0 nothing yet … 1 the orb is there
        self._animation = None
        self._spot = None       # bottom centre of the card on the desktop, while it is shown
        self._card = QRectF()
        self._drag = None
        self._state, self._state_words = "IDLE", "Ready"
        self._said = None       # (speaker, words)
        self._task = None       # what the assistant is doing, in words
        self._paused = False
        self._question = None   # (title, detail)
        self._scope = ScreenScope.OFF.value

        window = controller.window
        self.orb = Horizon(self)
        self.words = Words(self)
        self.sharing = Words(self)
        self.mic = IconButton("mic", "Turn the microphone off", window._toggle_mute, parent=self)
        self.live = IconButton("screen", "Start live control", controller.toggle_live, parent=self)
        self.type = IconButton("keyboard", "Type a message", controller.type_here, parent=self)
        self.pause = IconButton("pause", "Pause", self._pause_or_continue, parent=self)
        self.stop = IconButton("stop", "Stop", controller.stop, parent=self)
        self.main = IconButton("window", "Open the main window", controller.open_window, size=26, parent=self)
        self.shrink = IconButton("collapse", "Shrink to the orb", self.collapse, size=26, parent=self)
        self.leave_button = IconButton("close", "Hide", self.close, size=26, parent=self)
        for control in (self.main, self.shrink, self.leave_button):
            control.quiet = True
        self.allow = push("Allow", lambda: self.answered.emit(True), "primary")
        self.cancel = push("Cancel", lambda: self.answered.emit(False))
        for control in (self.allow, self.cancel):
            control.setParent(self)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.hide()

        self._linger = QTimer(self)  # the last words stay a moment, then the state returns
        self._linger.setSingleShot(True)
        self._linger.timeout.connect(self._forget_words)
        self._visit = QTimer(self)
        self._visit.setSingleShot(True)
        self._visit.setInterval(_VISIT)
        self._visit.timeout.connect(self._visit_over)
        self._refresh()

    # ── What it says ─────────────────────────────────────────────────────────

    def show_state(self, state, words=""):
        """The voice state, for example "LISTENING". `words` replaces its usual name."""
        self.orb.set_state(state)
        state = self.orb.state()
        if state != self._state and self._said and (
                state == "ERROR" or state in ("THINKING", "ACTING") and self._said[0] == "you"):
            self._said = None  # what matters now is that it failed, or that the turn has been taken
        self._state, self._state_words = state, words or state_words(state)
        muted = state == "MUTED"
        self.mic.show_as("mic_off" if muted else "mic",
                         "Turn the microphone on" if muted else "Turn the microphone off", "danger" if muted else "plain")
        self._refresh()

    def caption(self, speaker, words):
        """Words of "you" or the "assistant", while or after they are spoken."""
        if words:
            self._said = (speaker, words)
            self._linger.start(max(5000, min(20000, 70 * len(words))))
            self._refresh()

    def _forget_words(self):
        self._said = None
        self._refresh()

    def show_task(self, words, step=0, total=0, paused=False):
        """What the assistant is doing now; empty words end the task."""
        self._task = (f"Step {step} of {total}: {words}" if total and words else words) or None
        self._paused = bool(paused and self._task)
        self.orb.set_progress(step if self._task else 0, total if self._task else 0)
        self.pause.show_as(*(("play", "Continue", "warm") if self._paused else ("pause", "Pause", "plain")))
        self._refresh()

    def show_sharing(self, scope, words="", live=False):
        """What the assistant can see. It is always named in words while sharing is on."""
        self._scope = scope
        on = scope != ScreenScope.OFF.value
        self.sharing.show_parts((words if on else "", "PRI", False), most=1)
        self.live.show_as("screen_on" if live else "screen", self.live.accessibleName(), "on" if live else "plain")
        self.leave_button.show_as("close", "Hide and stop sharing" if on else "Hide")
        self._refresh()

    def ask(self, title, detail):
        """Put a permission question on the bar. The answer is a press on Allow or Cancel."""
        self._question = (title, detail)
        self._refresh()
        self.reveal("question")

    def end_question(self):
        if self._question:
            self._question = None
            self._refresh()
            self.leave("question")

    def _parts(self):
        if self._question:
            title, detail = self._question
            lines = detail.splitlines()[:_DETAIL_LINES]
            short = "\n".join(lines)
            if len(short) > _DETAIL:
                short = short[:_DETAIL].rsplit(" ", 1)[0] + " …"
            parts = [("Allow this?", "ACC", True), (title, "TEXT", True)]
            if short:
                parts.append((short, "TEXT_MED", False))
            if short != "\n".join(detail.splitlines()):
                parts.append(("There is more. Open the main window to read all of it.", "ACC", False))
            return parts
        speaker, said = self._said or ("", "")
        if self._task and not (speaker == "assistant" and self._state == "SPEAKING"):
            return [("Paused. " + self._task if self._paused else self._task, "TEXT", False)]
        if said:
            return [(f"“{said}”", "TEXT_DIM", False) if speaker == "you" else (said, "TEXT", False)]
        return [(self._state_words, "TEXT", True)]

    def _busy(self):
        return self._state in _BUSY or self._task is not None

    def _refresh(self):
        """Words, buttons and size after anything changed."""
        self.orb.set_held(self._paused or self._question is not None)  # it waits for the user
        self.words.show_parts(*self._parts(), most=40 if self._question else 3)
        self.stop.show_as("stop", "Stop", "danger" if self._busy() else "plain")
        shared = self.sharing.text()
        hint = "Your answer is needed" if self._question else self._state_words
        self.orb.setToolTip(f"{hint}. {shared + '. ' if shared else ''}Click to open the bar." if self.small else "")
        self.orb.setCursor(Qt.CursorShape.PointingHandCursor if self.small else Qt.CursorShape.ArrowCursor)
        if "visit" in self._reasons:
            self._visit.start()
        self._place()

    def _pause_or_continue(self):
        self.controller.runtime.control("continue" if self._paused else "pause")

    # ── Coming and going ─────────────────────────────────────────────────────

    def reveal(self, reason="user", small=False):
        """Bring the bar up. It stays until every reason for it is gone or the user hides it."""
        self._reasons.add(reason)
        if reason == "visit":
            self._visit.start()
        coming = not self.isVisible()
        if coming:
            self._spot = self._saved_spot()
            self._open, self._arrived = 0.0, 0.0
        if coming or self._leaving:
            self._leaving = False
            self.small = small
            if coming or not small:
                self._tight = small
            self._borrowed = not small and "away" in self._reasons
            self._refresh()
            if coming:
                self.show()
                self.raise_()
                hide_from_capture(self)  # the assistant must not read its own words off the screen
            self._go(0.0 if small else 1.0, 1.0, 220 if small else 360, self._shrunk if small else None)
        elif self.small and not small:
            self._change_size(False)
            self._borrowed = True

    def reasons(self):
        """Why it is on screen now."""
        return frozenset(self._reasons)

    def leave(self, reason):
        """One reason for the bar is gone. Without any left it folds back into the orb and goes."""
        if reason not in self._reasons:
            return
        self._reasons.discard(reason)
        if not self._reasons:
            self._leaving = True
            self._go(0.0, 0.0, 240, self.hide)
        elif self._reasons == {"away"} and self._borrowed:
            self._borrowed = False
            self._change_size(True)

    def collapse(self):
        """Shrink to the orb, or open again."""
        self._borrowed = False
        self._change_size(not self.small)

    def _change_size(self, small):
        self.small = small
        if not small:
            self._tight = False
        self._refresh()
        self._go(0.0 if small else 1.0, 1.0, 260, self._shrunk if small else None)

    def _shrunk(self):
        self._tight = True
        self._refresh()

    def _go(self, opened, arrived, milliseconds, done=None):
        """Move from where the bar is now to how far it should be open and there."""
        start = self._open, self._arrived

        def step(value):
            orb = card = value
            if arrived > start[1]:  # first the orb, then the bar grows out of it
                orb, card = _part(value, 0, .4), _part(value, .15, 1)
            elif arrived < start[1]:
                orb, card = _part(value, .6, 1), _part(value, 0, .85)
            self._open = _between(start[0], opened, card)
            self._arrived = _between(start[1], arrived, orb)
            self._arrange()

        def ended():
            self._animation = None
            if done:
                done()
        motion.stop(self._animation)
        self._animation = None
        self._animation = motion.animate(self, milliseconds, step, ended)

    def _visit_over(self):
        if "visit" in self._reasons:
            if self._busy() or self._question or self.underMouse():
                self._visit.start()
            else:
                self.leave("visit")

    def hideEvent(self, event):
        motion.stop(self._animation)
        self._animation = None
        self._visit.stop()
        self._reasons.clear()
        self._leaving = self._borrowed = False
        self._tight = self.small
        self._open, self._arrived = (0.0 if self.small else 1.0), 1.0
        super().hideEvent(event)

    def closeEvent(self, event):
        self.controller.runtime.set_scope(ScreenScope.OFF)
        super().closeEvent(event)

    # ── Place and size ───────────────────────────────────────────────────────

    def _saved_spot(self):
        """Where the user left it, or the middle of the lower edge of the screen in use."""
        saved = self._preferences().value("bar_place", None)
        if isinstance(saved, QPoint) and QApplication.screenAt(saved - QPoint(0, 20)):
            return saved
        area = (QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()).availableGeometry()
        return QPoint(area.center().x(), area.bottom() - 24)

    def _sharing_width(self):
        text = self.sharing.text()
        return round(QFontMetricsF(QFont(TEXT_FONT, 11)).horizontalAdvance(text)) + 12 if text else 0

    def _words_width(self):
        beside = 0 if self._question else self._sharing_width() + 3 * 28  # a question starts with a short line
        return WIDTH - 2 * _SIDE - beside

    def _card_size(self):
        if self._tight:
            return _DOT + (44 if self._busy() else 0), _DOT
        tall = max(26, self.words.tall(self._words_width())) + (46 if self._question else 0)
        return WIDTH, tall + 78

    def _place(self):
        """The bottom centre stays where the user put it; the card stays on the screen."""
        if self._spot is None:
            self._spot = self._saved_spot()
        where = self._spot
        screen = QApplication.screenAt(where - QPoint(0, 20)) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        wide, tall = self._card_size()
        left = where.x() - (_DOT if self._tight else wide) // 2
        left = max(area.left(), min(left, area.right() + 1 - wide))
        top = max(area.top(), min(where.y() - tall, area.bottom() + 1 - tall))
        self.setGeometry(left - _EDGE, top - _EDGE, wide + 2 * _EDGE, tall + 2 * _EDGE)
        self._arrange()

    def _arrange(self):
        """Put everything where it belongs for how far the bar is open."""
        amount = 0.0 if self._tight else self._open
        full = QRectF(self.rect()).adjusted(_EDGE, _EDGE, -_EDGE, -_EDGE)
        if self._tight:
            circle = QRectF(full.left(), full.top(), _DOT, _DOT)
            self._card = full
        else:  # the bar grows out of the orb's own place
            middle = max(full.left() + _DOT / 2, min(full.right() - _DOT / 2, self._spot.x() - self.x()))
            circle = QRectF(middle - _DOT / 2, full.bottom() - _DOT, _DOT, _DOT)
            self._card = QRectF(
                _between(circle.left(), full.left(), amount), _between(circle.top(), full.top(), amount),
                _between(circle.width(), full.width(), amount), _between(circle.height(), full.height(), amount))
        shown = _part(amount, .5, 1)

        # The lower row: orb and line on the left, the round buttons on the right.
        middle = full.bottom() - _between(_DOT / 2, 38, amount)
        right = full.right() - _SIDE + 4
        for control in (self.stop, self.pause, self.type, self.live, self.mic):
            wanted = control is not self.pause or self._task is not None
            control.set_presence(shown)
            control.setVisible(wanted and shown > 0)
            if wanted:
                right -= control.width()
                control.move(round(right), round(middle - control.height() / 2))
                right -= 6
        if self._tight and self._busy():
            self.stop.set_presence(1)
            self.stop.move(round(circle.right() + 1), round(circle.center().y() - self.stop.height() / 2))
            self.stop.show()
        orb_left = _between(circle.center().x() - _ORB / 2, full.left() + 9, amount)
        end = max(orb_left + _ORB, right - 12)
        self.orb.setGeometry(0, round(middle - 32), round(end), 64)  # no wider, so its frames leave the buttons alone
        self.orb.set_layout(_ORB, orb_left, orb_left + _ORB, end)
        self.orb.set_reach(_part(amount, .25, 1))
        self.orb.set_orb_presence(self._arrived)
        self.orb.lower()

        # The upper row: words, what is shared, and the small window buttons.
        top = full.top() + 12
        wide = self._words_width()
        self.words.setGeometry(round(full.left() + _SIDE), round(top + 3), wide, self.words.tall(wide) + 2)
        self.words.set_presence(shown)
        right = full.right() - 9
        for control in (self.leave_button, self.shrink, self.main):
            right -= control.width()
            control.move(round(right), round(top - 2))
            control.set_presence(shown)
            control.setVisible(shown > 0)
            right -= 2
        wide = self._sharing_width()
        self.sharing.setGeometry(round(right - wide), round(top + 3), wide, 24)
        self.sharing.set_presence(shown if wide else 0)
        top, right = self.words.geometry().bottom() + 10, round(full.right() - _SIDE)
        for control in (self.allow, self.cancel):
            control.setVisible(self._question is not None and shown > .6)
            control.setFixedSize(max(92, control.sizeHint().width()), 34)
            right -= control.width()
            control.move(right, top)
            right -= 8
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setOpacity(self._arrived)
            edge = C.ACC if self._question else C.PRI if self._tight and self._scope != ScreenScope.OFF.value else None
            round_corner = self._card.height() / 2
            paint_card(painter, self._card, round_corner if self._tight else min(
                round_corner, _between(round_corner, 26, min(1, self._open * 2))), edge)
        finally:
            painter.end()

    # ── Mouse ────────────────────────────────────────────────────────────────

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.globalPosition().toPoint(), self.pos(), False)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        spot = event.globalPosition().toPoint()
        start, origin, moving = self._drag
        if moving or (spot - start).manhattanLength() >= QApplication.startDragDistance():
            self._drag = (start, origin, True)
            self.move(origin + spot - start)

    def mouseReleaseEvent(self, event):
        if self._drag is None:
            return
        moved = self._drag[2]
        self._drag = None
        if moved:
            wide = _DOT if self._tight else self.width() - 2 * _EDGE
            self._spot = QPoint(self.x() + _EDGE + wide // 2, self.y() + self.height() - _EDGE)
            self._preferences().setValue("bar_place", self._spot)
            self._place()
        elif self.orb.orb_rect().translated(self.orb.x(), self.orb.y()).contains(
                QPointF(self.mapFromGlobal(event.globalPosition().toPoint()))):
            self.collapse()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        for control in (self.main, self.mic, self.live, self.stop, self.leave_button):
            menu.addAction(control.accessibleName()).triggered.connect(lambda _=False, chosen=control: chosen.clicked.emit())
        menu.exec(event.globalPos())
        menu.deleteLater()
