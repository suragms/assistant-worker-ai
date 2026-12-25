"""The lit line: the orb's horizon, running out across the surface it sits on.

It shows the last moments of sound, travelling towards whoever takes them in. While the
user speaks, ripples run into the orb; while the assistant answers, swells run out of it.
Without sound its shape says what is going on: a bead travels while the assistant thinks
or acts, the line fills up step by step during a task, and it is grey, dashed or broken
when the microphone is off, the assistant is offline or something failed.
"""
from __future__ import annotations

import math
import time
from collections import deque

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

from theme import C
from widgets.voice_orb import _TURNING, VoiceOrbWidget, _alpha, _mix

_SPAN = 560.0     # sound is drawn at most this far from the orb, in pixels
_FLOW = 620.0     # pixels per second that sound travels
_MOMENT = .02     # seconds between two remembered sound levels
_PAST = int(_SPAN / _FLOW / _MOMENT) + 2
_GAPS = 7.5, 18.0  # pixels between two points of the curve, for ripples and for swells
_TALLEST = 30.0   # highest wave, in pixels
_GLOW = (13, .02), (9, .035), (6, .06), (3.5, .1)  # width and strength; in steps too small to see an edge

# rest: height in pixels without sound, loud: how much sound raises it (0 … 1),
# swell: 0 short ripples … 1 long swells, way: -1 into the orb, 1 out of it.
_CALM = dict(rest=.9, loud=0.0, swell=1.0, way=1)
_FLAT = dict(rest=0.0, loud=0.0, swell=1.0, way=1)
_LINES = {
    "IDLE": _CALM,
    "WAKE": dict(rest=2.4, loud=.6, swell=0.0, way=-1),
    "LISTENING": dict(rest=1.3, loud=1.0, swell=0.0, way=-1),
    "SPEAKING": dict(rest=1.6, loud=1.0, swell=1.0, way=1),
}
_WORDS = {
    "IDLE": "Ready", "WAKE": "Listening", "UNDERSTANDING": "Thinking", "ACTING": "Working",
    "INTERRUPTED": "Stopped", "MUTED": "Microphone off", "ERROR": "Something went wrong",
}


def state_words(state: str) -> str:
    """What a state is called on screen."""
    return _WORDS.get(state, state.capitalize())


class Horizon(VoiceOrbWidget):
    """The voice orb with its horizon running out on both sides."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(0, 0)
        self._place = (56.0, 0.0, 0.0, None)  # orb size, its left edge, where the line starts and ends
        self._span = _SPAN
        self._reach = 1.0
        self._orb_presence = 1.0
        self._shape = dict(_CALM)
        self._past = [0.0] * _PAST  # newest first
        self._moment = 0.0
        self._wave_at = 0.0
        self._bead_at = 0.0
        self._quiet = False
        self._voice = deque(maxlen=1500)  # (time, loudness) of the assistant's own speech, 20 ms apart
        self._voice_end = 0.0
        self._heard = False  # whether loudness is known at all since this state began
        self._progress = (0, 0)
        self._filled = 0.0
        self._held = False  # the task is paused

    # ── Public API ───────────────────────────────────────────────────────────

    def set_layout(self, orb, left, start=0.0, end=None):
        """Orb of `orb` pixels with its left edge at `left`; the line runs from `start` to `end`."""
        self._place = (float(orb), float(left), float(start), end)
        self._measure()
        self.update()

    def _measure(self):
        """Sound enters or leaves at the end of the visible line, however short it is."""
        size, left, start, end = self._place
        centre, radius = left + size / 2, size * .37
        end = self.width() if end is None else end
        self._span = max(40.0, min(_SPAN, max(end - centre - radius, centre - radius - start)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._measure()

    def orb_rect(self) -> QRectF:
        size, left, _, _ = self._place
        return QRectF(left, (self.height() - size) / 2, size, size)

    def set_reach(self, reach):
        """How far the line has run out: 0 only the orb … 1 the whole line."""
        self._reach = max(0.0, min(1.0, float(reach)))
        self.update()

    def set_orb_presence(self, presence):
        """For openings: 0 no orb yet … 1 fully there."""
        self._orb_presence = max(0.0, min(1.0, float(presence)))
        self.update()

    def push_visemes(self, frames, hop, at):
        """Thread-safe: loudness of the assistant's own speech, `hop` seconds apart, sounding from `at`."""
        self._voice.extend((at + index * hop, frame[0]) for index, frame in enumerate(frames))

    def set_audio_level(self, raw: float) -> None:
        super().set_audio_level(raw)
        self._heard = True

    def set_state(self, state: str) -> None:
        way, before = self._flow()["way"], self._state
        super().set_state(state)
        if self._state != before:
            self._heard = False
            self._target_level = 0.0
            if before == "SPEAKING":
                self._voice.clear()
        if self._flow()["way"] != way or self._state not in _LINES:
            self._past = [0.0] * _PAST  # another speaker starts with an empty line
        self._describe()

    def set_progress(self, step, total):
        """Step `step` of `total` is running, also while it speaks in between; `total` 0 ends it."""
        self._progress = (max(0, int(step)), max(0, int(total)))
        if not self._progress[1]:
            self._filled = 0.0
        elif not self._timer.isActive():
            self._filled = self._goal()
        self._describe()
        self.update()

    def progress(self):
        return self._progress

    def set_held(self, held):
        """A paused task: the bead stands still and turns into a pause sign."""
        if bool(held) != self._held:
            self._held = bool(held)
            self._sync_timer()
            self.update()

    def _stands_still(self):
        return super()._stands_still() or self._held and self._state in _TURNING

    def state(self):
        """The state in its plain form, for example IDLE for READY."""
        return self._shown_state()

    def _describe(self):
        step, total = self._progress
        self.setAccessibleDescription(state_words(self._shown_state()) + (f", step {step} of {total}" if total else ""))

    def set_muted(self, muted: bool) -> None:
        super().set_muted(muted)
        self._describe()

    # ── Motion ───────────────────────────────────────────────────────────────

    def _flow(self):
        return _LINES.get(self._shown_state(), _FLAT)

    def _turns(self):
        # With a line to show it, thinking is a bead on the line; the orb itself stays level.
        return self._reach < .5 and super()._turns()

    def _calm(self):
        # Listening is where the assistant rests: without sound it costs no more than being idle.
        return super()._calm() or self._state == "LISTENING" and self._quiet

    def _goal(self):
        """Part of the line that is filled: the steps that are done."""
        step, total = self._progress
        return max(0, step - 1) / total if total else 0.0

    def _follow_voice(self):
        """Take the loudness that is leaving the speakers right now."""
        now, level = time.time(), None
        while self._voice and self._voice[0][0] <= now:
            self._voice_end, level = self._voice.popleft()
        if self._voice_end and now > self._voice_end + .12:  # nothing sounds any more
            self._target_level, self._voice_end = 0.0, 0.0
        elif level is not None:
            self.set_audio_level(level)

    def advance(self, dt):
        if self._state == "SPEAKING":
            self._follow_voice()
        super().advance(dt)
        ease, goal = 1 - math.exp(-dt / .12), self._flow()
        if self._state == "SPEAKING" and not self._heard:
            goal = dict(goal, rest=5.0)  # a voice without a known loudness still shows that it speaks
        for name in ("rest", "loud", "swell"):
            self._shape[name] += (goal[name] - self._shape[name]) * ease
        self._moment += dt
        while self._moment >= _MOMENT:
            self._moment -= _MOMENT
            self._past.insert(0, self._audio_level)
            self._past.pop()
        self._wave_at += dt
        # There and back while thinking; always outwards while acting.
        self._bead_at = (self._bead_at + dt / (1.5 if self._state == "ACTING" else 3.2)) % 1.0
        self._filled += (self._goal() - self._filled) * (1 - math.exp(-dt / .25))
        quiet = self._target_level < .02 and max(self._past) < .02
        if quiet != self._quiet:
            self._quiet = quiet
            if self._timer.isActive():
                self._sync_timer()

    def _settle(self):
        super()._settle()
        if not self._turns():
            self._angle = 0.0  # level with its line
        self._shape = dict(self._flow())
        self._past = [0.0] * _PAST
        self._bead_at = 1 / 3 if self._state == "ACTING" else 1 / 6
        self._filled = self._goal()
        self._wave_at = 0.0

    def sound_at(self, distance):
        """Sound level 0 … 1 that is `distance` pixels from the orb now."""
        if not 0 <= distance <= self._span:
            return 0.0
        away = distance if self._flow()["way"] > 0 else self._span - distance
        place = away / _FLOW / _MOMENT
        first = min(int(place), _PAST - 2)
        part = place - first
        return self._past[first] * (1 - part) + self._past[first + 1] * part

    def _height(self, distance, tall, length):
        """Height of the line above its resting place, in pixels."""
        line, still, span = self._shape, not self._timer.isActive(), self._span
        near = min(1.0, distance / 26)
        length = min(length, span)
        edge = max(0.0, 1 - max(0.0, distance - length * .55) / (length * .45))
        shape = near * near * (3 - 2 * near) * edge * edge * (3 - 2 * edge)
        if not shape:
            return 0.0
        if still:  # one glance must tell who is speaking
            loud = .75 * line["loud"] * (1 - distance / span if self._flow()["way"] > 0 else distance / span)
        else:
            loud = line["loud"] * self.sound_at(distance) ** .7
        clock = self._wave_at
        ripple = .74 * math.sin(distance / 6.6 + clock * 21) + .26 * math.sin(distance / 3.9 + clock * 29)
        swell = .76 * math.sin(distance / 25 - clock * 7.5) + .24 * math.sin(distance / 14 - clock * 11)
        mixed = ripple * (1 - line["swell"]) + swell * line["swell"]
        return shape * mixed * (line["rest"] + loud * tall)

    # ── Painting ─────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            if not painter.isActive():
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            size, left, start, end = self._place
            middle, radius = self.height() / 2, size * .37
            centre = left + size / 2
            end = self.width() if end is None else end
            level = abs(math.cos(math.radians(self._angle))) ** 6
            self._rim_light = .85 * min(1.0, self._reach * 4) * level
            if self._reach > 0:
                for origin, limit in ((centre + radius, end), (centre - radius, start)):
                    length = abs(limit - origin) * self._reach
                    if (limit - origin) * (1 if origin > centre else -1) > 6 and length > 1:
                        painter.save()
                        painter.translate(origin, middle)
                        if origin < centre:
                            painter.scale(-1, 1)
                        self._paint_line(painter, length, main=origin > centre)
                        painter.restore()
            if self._orb_presence > 0:
                painter.setOpacity(self._orb_presence)
                painter.translate(centre, middle)
                scale = .6 + .4 * self._orb_presence
                painter.scale(scale, scale)
                self._paint_orb(painter, size)
        finally:
            painter.end()

    def _pen(self, length, colour, strength, width):
        """Bright at the orb, gone at the far end."""
        fade = QLinearGradient(0, 0, length, 0)
        fade.setColorAt(0.0, _alpha(colour, strength))
        fade.setColorAt(.5, _alpha(colour, strength * .8))
        fade.setColorAt(1.0, _alpha(colour, 0))
        # The curve is round already, so the cheap join looks the same.
        return QPen(fade, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.BevelJoin)

    def _curve(self, length):
        """The line as a path from the orb outwards; straight where nothing moves."""
        path = QPainterPath(QPointF(0, 0))
        tall = min(_TALLEST, self.height() / 2 - 4)
        if self._shape["rest"] + self._shape["loud"] > .05:
            gap = _GAPS[self._shape["swell"] > .9]
            points = [QPointF(index * gap, -self._height(index * gap, tall, length))
                      for index in range(int(min(length, self._span) / gap) + 1)]
            for here, following in zip(points, points[1:]):  # through the midpoints, so it stays round
                path.quadTo(here, (here + following) / 2)
        path.lineTo(length, 0)
        return path

    def _paint_line(self, painter, length, main):
        state = self._shown_state()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if state in ("MUTED", "OFFLINE"):
            pen = self._pen(length, QColor(C.TEXT_DIM), .8, 1.6)
            if state == "OFFLINE":
                pen.setDashPattern([4, 5])
            painter.setPen(pen)
            painter.drawLine(QPointF(0, 0), QPointF(length, 0))
            return
        _, tint = self._accent()
        dark = QColor(C.BG).lightnessF() < .5
        core = _mix(tint, QColor("white"), .62) if dark else tint
        if state == "ERROR":
            painter.setPen(self._pen(length, tint, 1, 2.2))
            gap = min(26.0, length / 4)
            painter.drawLine(QPointF(0, 0), QPointF(gap, 0))
            painter.drawLine(QPointF(gap + 14, 6), QPointF(length, 6))
            return
        path = self._curve(length)
        turning = state in _TURNING
        strength = .55 if turning or state in ("IDLE", "INTERRUPTED") else 1.0
        silent = self._quiet and self._timer.isActive()  # waves of one or two pixels: a straight glow will do
        for width, light in _GLOW if silent else _GLOW[1:]:  # on a wave the faintest step is not seen
            painter.setPen(self._pen(length, tint, light * strength * (1 if dark else .8), width))
            if silent:
                painter.drawLine(QPointF(0, 0), QPointF(length, 0))
            else:
                painter.drawPath(path)
        painter.setPen(self._pen(length, core, .95 * strength + .05, 2.0))
        painter.drawPath(path)
        if turning and main:
            self._paint_task(painter, length, tint, core)

    def _paint_task(self, painter, length, tint, core):
        """The bead, and in a plan the steps that are done."""
        step, total = self._progress
        reach = min(length, self._span) * (.94 if total else 1)
        begin, end = 0.0, reach
        if total:
            done = self._filled * reach
            painter.setPen(QPen(tint, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            if done > 1:
                painter.drawLine(QPointF(0, 0), QPointF(done, 0))
            for number in range(1, total + 1):
                x = reach * number / total
                painter.setPen(QPen(tint if number < step else QColor(C.TEXT_DIM), 1.6))
                painter.drawLine(QPointF(x, -5), QPointF(x, 5))
            begin, end = done, done + reach / total
        if self._state == "ACTING":
            along = self._bead_at
            light = min(1.0, 4 * along, 4 * (1 - along))  # fades in and out at the ends
        else:
            along, light = .5 - .5 * math.cos(2 * math.pi * self._bead_at), 1.0
        x = begin + (end - begin) * along
        if self._held:
            painter.setPen(QPen(core, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for side in (-3.5, 3.5):
                painter.drawLine(QPointF(x + side, -5), QPointF(x + side, 5))
            return
        tail = min(70.0, (end - begin) * .45)
        streak = QLinearGradient(x - tail, 0, x + tail, 0)
        streak.setColorAt(0, _alpha(core, 0))
        streak.setColorAt(.5, _alpha(core, light))
        streak.setColorAt(1, _alpha(core, 0))
        painter.setPen(QPen(streak, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        painter.drawLine(QPointF(max(begin, x - tail), 0), QPointF(min(end, x + tail), 0))
        spot = QRadialGradient(x, 0, 13)
        spot.setColorAt(0, _alpha(tint, .55 * light))
        spot.setColorAt(1, _alpha(tint, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(spot)
        painter.drawEllipse(QPointF(x, 0), 13, 13)
        painter.setBrush(_alpha(core, light))
        painter.drawEllipse(QPointF(x, 0), 3.4, 3.4)
