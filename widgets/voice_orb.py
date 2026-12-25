"""
Assistant Worker voice orb: a dark glass sphere with a lit horizon.

The horizon line carries the state, so it reads by shape and not by colour alone:
- idle: a calm, nearly flat line
- listening: a fine ripple that follows the microphone
- thinking / acting: the horizon turns while a glint runs around the rim
- speaking: a warm, layered swell that follows the voice
- muted: a flat line with a slash; offline: an empty dashed ring; error: a broken line

The sphere is painted once into a small pixmap. Each frame only adds the horizon,
at the frame rate the resource governor allows. Audio level updates are thread-safe.
"""

from __future__ import annotations

import math
import time
import weakref

from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF, pyqtSignal, QEvent
from PyQt6.QtGui import (
    QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import QWidget, QSizePolicy
from theme import C
from widgets.lifetime import when_gone

# Noise floor: audio levels below this are treated as silence
_NOISE_FLOOR = 0.04

_POINTS = 28
_STILL = {"MUTED", "OFFLINE", "INTERRUPTED", "ERROR"}

# height: resting wave height, react: extra height from audio, waves: ripples across,
# speed: travel per second, spin: degrees per second, warm: 0 accent … 1 amber,
# glow: halo strength, still: wave height used when motion is reduced.
_LOOKS = {
    "IDLE":          dict(height=.05, react=0,   waves=.8,  speed=1.2, spin=0,   warm=0,  glow=.35, still=.06),
    "WAKE":          dict(height=.16, react=.3,  waves=1.2, speed=4,   spin=0,   warm=0,  glow=.8,  still=.16),
    "LISTENING":     dict(height=.07, react=.55, waves=2.1, speed=6,   spin=0,   warm=0,  glow=.7,  still=.24),
    "UNDERSTANDING": dict(height=.12, react=0,   waves=1.0, speed=2.4, spin=55,  warm=0,  glow=.5,  still=.12),
    "THINKING":      dict(height=.12, react=0,   waves=1.0, speed=2.4, spin=75,  warm=0,  glow=.5,  still=.12),
    "ACTING":        dict(height=.12, react=0,   waves=1.0, speed=2.4, spin=120, warm=1,  glow=.6,  still=.12),
    "SPEAKING":      dict(height=.16, react=.5,  waves=1.1, speed=4.4, spin=0,   warm=1,  glow=.9,  still=.34),
    "INTERRUPTED":   dict(height=0,   react=0,   waves=1.0, speed=0,   spin=0,   warm=0,  glow=.3,  still=0),
    "ERROR":         dict(height=0,   react=0,   waves=1.0, speed=0,   spin=0,   warm=0,  glow=.3,  still=0),
}
_LOOKS["MUTED"] = _LOOKS["OFFLINE"] = dict(_LOOKS["INTERRUPTED"], glow=0)
_TURNING = {"UNDERSTANDING", "THINKING", "ACTING"}


def _mix(a: QColor, b: QColor, amount: float) -> QColor:
    return QColor(*(int(x + (y - x) * amount) for x, y in
                    zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue()))))


def _alpha(colour: QColor, alpha: float) -> QColor:
    result = QColor(colour)
    result.setAlphaF(max(0.0, min(1.0, alpha)))
    return result


def _lit(colour: QColor) -> QColor:
    """The glass is dark in every theme, so the light in it is bright even where the accent is dark."""
    hue, saturation, lightness, _ = colour.getHslF()
    return QColor.fromHslF(max(0.0, hue), saturation, max(.7, lightness))


class VoiceOrbWidget(QWidget):
    """Voice state indicator; see the module text for what each state looks like."""
    _policy_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(200, 200)
        self._rim_light = 0.0  # how bright the horizon still is where it meets the rim

        # ── Audio ────────────────────────────────────────────────────────
        self._target_level:   float = 0.0   # raw from audio thread
        self._audio_level:    float = 0.0   # smoothed

        # ── Visual state ────────────────────────────────────────────────
        self._state = "IDLE"
        self._muted = False
        self._reduce_motion = False
        self._last_tick = time.monotonic()
        self.setAccessibleName("Assistant voice state")

        # ── Animation clocks ────────────────────────────────────────────
        self._travel = 0.0   # wave position (radians)
        self._angle  = 0.0   # horizon angle (degrees)
        self._look   = dict(_LOOKS["IDLE"])  # eased towards the state's look

        # ── Accent colours; None follows the live theme ─────────────────
        self._colors = None
        self._sphere = None  # (key, halo pixmap, sphere pixmap)

        # ── Timer ─────────────────────────────────────────────────
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.setInterval(50)
        self._policy_changed.connect(self._sync_timer)

        # Connect to ResourceGovernor if available
        try:
            from core.resource_governor import get_resource_governor
            governor = get_resource_governor()
            reference = weakref.ref(self)
            def changed(pressure, policy):
                widget = reference()
                if widget is not None:
                    widget._policy_changed.emit()
            governor.add_listener(changed)
            when_gone(self, governor.remove_listener, changed)
        except Exception:
            pass

    # ── Public API ───────────────────────────────────────────────────────────

    def set_audio_level(self, raw: float) -> None:
        """Thread-safe: update audio level from audio thread (0.0–1.0)."""
        level = max(0.0, float(raw) - _NOISE_FLOOR) / (1.0 - _NOISE_FLOOR)
        self._target_level = max(0.0, min(1.0, level))

    def set_state(self, state: str) -> None:
        """Update visual state. Called from Qt thread via signal."""
        aliases = {"READY": "IDLE", "SLEEPING": "IDLE", "PROCESSING": "UNDERSTANDING", "CONNECTED": "IDLE",
                   "MIC OFF": "MUTED", "MIC_OFF": "MUTED", "SENDING": "UNDERSTANDING"}
        state = aliases.get(state.upper(), state.upper())
        if state not in {"IDLE", "WAKE", "LISTENING", "UNDERSTANDING", "THINKING", "ACTING", "SPEAKING", "INTERRUPTED", "MUTED", "OFFLINE", "ERROR"}:
            state = "IDLE"
        self._state = state
        self.setAccessibleDescription(state.capitalize())
        self._sync_timer()
        self.update()

    def set_muted(self, muted: bool) -> None:
        """Update muted state."""
        self._muted = bool(muted)
        self._sync_timer()
        self.update()

    def set_colors(self, primary: str, light: str = "", dark: str = "") -> None:
        """Pin the accent instead of following the theme. `light` and `dark` are optional."""
        self._colors = (primary, light, dark)
        self.update()

    # ── Compatibility shims for HudCanvas API ───────────────────────────────

    def push_visemes(self, *args, **kwargs):
        pass

    def glance(self, *args, **kwargs):
        pass

    # ── Animation loop ───────────────────────────────────────────────────────

    def set_reduce_motion(self, enabled):
        self._reduce_motion = bool(enabled)
        self._sync_timer()
        self.update()

    def _calm(self):
        """Whether the low frame rate is enough for what is shown now."""
        return self._state == "IDLE"

    def _stands_still(self):
        return self._reduce_motion or self._muted or self._state in _STILL

    def _sync_timer(self):
        win = self.window()
        if not self.isVisible() or (win and win.isMinimized()) or self._stands_still():
            self._timer.stop()
            self._settle()
        else:
            try:
                from core.resource_governor import get_resource_governor
                policy = get_resource_governor().get_effective_policy()
                fps = policy.animation_fps_idle if self._calm() else policy.animation_fps_active
                interval = max(16, int(1000 / max(1, fps)))
            except Exception:
                interval = 50 if self._calm() else 16
            if not self._timer.isActive() or self._timer.interval() != interval:
                self._timer.start(interval)

    def showEvent(self, event):
        super().showEvent(event)
        if self.window():
            self.window().installEventFilter(self)
        self._last_tick = time.monotonic()
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.WindowStateChange:
            self._sync_timer()
        return super().eventFilter(watched, event)

    def _tick(self):
        win = self.window()
        if win and win.isMinimized():
            self._timer.stop()
            return
        now = time.monotonic()
        dt = min(.1, now - self._last_tick)
        self._last_tick = now
        self.advance(dt)
        self.update()

    def _turns(self):
        """Whether the horizon turns in the current state."""
        return self._state in _TURNING

    def advance(self, dt):
        """Move everything on by `dt` seconds."""
        target, ease = _LOOKS[self._state], 1 - math.exp(-dt / .14)
        for name, value in target.items():
            self._look[name] += (value - self._look[name]) * ease
        self._travel = (self._travel + dt * self._look["speed"]) % (2 * math.pi)
        if target["spin"] and self._turns():
            self._angle = (self._angle + dt * self._look["spin"]) % 360
        else:  # come to rest level, the short way round
            self._angle += ((self._angle + 180) % 360 - 180) * -ease
        tau = .035 if self._target_level > self._audio_level else .22
        self._audio_level += (self._target_level-self._audio_level) * (1-math.exp(-dt/tau))

    def _settle(self):
        """Without a running timer the state is shown at once, in a still pose."""
        self._look = dict(_LOOKS[self._state])
        self._travel = 1.5 * math.pi  # crest in the middle
        self._angle = -32.0 if self._turns() else 0.0
        self._audio_level = 0.0

    # ── Paint dispatch ───────────────────────────────────────────────────────

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            if not painter.isActive():
                return
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(self.width() / 2, self.height() / 2)
            self._paint_orb(painter, min(self.width(), self.height()))
        finally:
            painter.end()

    def _shown_state(self):
        return "MUTED" if self._muted else self._state

    def _accent(self):
        """The accent, and the colour the current state gives the light."""
        cool = QColor(self._colors[0] if self._colors else C.PRI)
        if self._shown_state() == "ERROR":
            return cool, QColor(C.RED)
        return cool, _mix(cool, QColor(C.ACC), self._look["warm"])

    def _paint_orb(self, painter, size):
        """The orb in a square of `size`, centred on the painter's origin."""
        radius = size * .37
        state = self._shown_state()
        if state == "OFFLINE":
            self._draw_offline(painter, radius)
            return
        cool, tint = self._accent()
        halo, sphere = self._pixmaps(size, radius, cool, tint)
        corner = QPointF(-size / 2, -size / 2)
        level = self._audio_level
        glow = 0 if state == "MUTED" else self._look["glow"]
        whole = painter.opacity()
        if glow:
            breath = .06 * math.sin(self._travel) if self._timer.isActive() else 0
            painter.setOpacity(whole * max(0.0, min(1.0, glow * .75 + level * .4 + breath)))
            painter.drawPixmap(corner, halo)
            painter.setOpacity(whole)
        painter.drawPixmap(corner, sphere)
        if state == "MUTED":
            self._draw_muted(painter, radius)
        elif state == "ERROR":
            self._draw_error(painter, radius, tint)
        else:
            self._draw_horizon(painter, radius, tint, level)
            if self._turns():
                self._draw_glint(painter, radius, tint)

    def _pixmaps(self, size, radius, cool, tint):
        """Halo and sphere, repainted only when size, scale or colour changes."""
        ratio = self.devicePixelRatioF()
        # Coarse tint steps: easing between states must not rebuild pixmaps every frame.
        step = tuple(value // 24 for value in tint.getRgb()[:3])
        key = (size, ratio, cool.rgb(), step)
        if self._sphere and self._sphere[0] == key:
            return self._sphere[1:]

        def blank():
            pixmap = QPixmap(max(1, math.ceil(size * ratio)), max(1, math.ceil(size * ratio)))
            pixmap.setDevicePixelRatio(ratio)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.translate(size / 2, size / 2)
            return pixmap, painter

        halo, painter = blank()
        gradient = QRadialGradient(0, 0, size / 2)
        edge = radius / (size / 2)
        gradient.setColorAt(edge * .9, _alpha(tint, .60))
        gradient.setColorAt((edge + 1) / 2, _alpha(tint, .16))
        gradient.setColorAt(1.0, _alpha(tint, 0))
        painter.setBrush(gradient)
        painter.drawEllipse(QPointF(0, 0), size / 2, size / 2)
        painter.end()

        sphere, painter = blank()
        hue, saturation = max(0.0, cool.hueF()), cool.saturationF()
        body = QLinearGradient(0, -radius, 0, radius)
        body.setColorAt(0.0, QColor.fromHsvF(hue, min(1.0, saturation + .1), .16))
        body.setColorAt(0.55, QColor.fromHsvF(hue, min(1.0, saturation + .2), .10))
        body.setColorAt(1.0, QColor.fromHsvF(hue, min(1.0, saturation + .1), .34))
        painter.setBrush(body)
        painter.drawEllipse(QPointF(0, 0), radius, radius)
        rim = QLinearGradient(0, -radius, 0, radius)
        rim.setColorAt(0.0, QColor(255, 255, 255, 90))
        rim.setColorAt(0.45, QColor(255, 255, 255, 18))
        rim.setColorAt(1.0, QColor(255, 255, 255, 60))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(rim, max(1.0, radius * .03)))
        painter.drawEllipse(QPointF(0, 0), radius * .985, radius * .985)
        painter.end()
        self._sphere = (key, halo, sphere)
        return halo, sphere

    def _wave(self, radius, height, shift, waves):
        """Points of the horizon, from rim to rim; the height fades out at both ends."""
        points = []
        for index in range(_POINTS + 1):
            x = -1 + 2 * index / _POINTS
            swell = (.72 * math.sin(math.pi * waves * x - self._travel + shift)
                     + .28 * math.sin(math.pi * waves * 1.7 * x + 2 * self._travel + shift))
            points.append(QPointF(x * radius, -swell * height * radius * (1 - x * x) ** 1.4))
        return points

    @staticmethod
    def _line(points):
        path = QPainterPath(points[0])
        for point in points[1:]:
            path.lineTo(point)
        return path

    def _draw_horizon(self, painter, radius, tint, level):
        look, tint = self._look, _lit(tint)
        height = look["still"] if not self._timer.isActive() else look["height"] + look["react"] * level
        inner = radius * .95
        painter.save()
        painter.rotate(self._angle)

        # Lit water below the horizon, closed along the rim so no clipping is needed.
        points = self._wave(inner, height, 0, look["waves"])
        water = self._line(points)
        water.arcTo(QRectF(-inner, -inner, inner * 2, inner * 2), 0, -180)
        light = QLinearGradient(0, -height * inner, 0, inner)
        light.setColorAt(0.0, _alpha(tint, .78))
        light.setColorAt(0.35, _alpha(tint, .30))
        light.setColorAt(1.0, _alpha(tint, .12))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(light)
        painter.drawPath(water)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        # Speaking adds echo lines; `warm` fades them in and out with the state.
        if look["warm"] > .6:
            for number in (1, 2):
                echo = QPen(_alpha(tint, (.62 - .2 * number) * look["warm"]), max(1.0, radius * .035))
                painter.setPen(echo)
                painter.drawPath(self._line(self._wave(inner, height * (1 + .35 * number), number * 1.1,
                                                       look["waves"])))
        white = _mix(tint, QColor("white"), .75)
        crest = QLinearGradient(-inner, 0, inner, 0)
        crest.setColorAt(0.0, _alpha(white, self._rim_light))
        crest.setColorAt(0.5, white)
        crest.setColorAt(1.0, _alpha(white, self._rim_light))
        painter.setPen(QPen(crest, max(1.4, radius * .07), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(self._line(points))
        painter.restore()

    def _draw_glint(self, painter, radius, tint):
        pen = QPen(_mix(tint, QColor("white"), .5), max(1.6, radius * .07))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        ring = radius * 1.14
        start = -self._angle * 2  # twice the horizon's turn, so the two never lock together
        painter.drawArc(QRectF(-ring, -ring, ring * 2, ring * 2), int((start % 360) * 16), 70 * 16)

    def _draw_muted(self, painter, radius):
        pen = QPen(QColor("#a0a9b9"), max(1.6, radius * .08))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(-radius * .55, 0), QPointF(radius * .55, 0))
        painter.drawLine(QPointF(-radius * .38, radius * .38), QPointF(radius * .38, -radius * .38))

    def _draw_error(self, painter, radius, tint):
        pen = QPen(_mix(tint, QColor("white"), .3), max(1.8, radius * .09))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        drop = radius * .14
        painter.drawLine(QPointF(-radius * .62, -drop), QPointF(-radius * .12, -drop))
        painter.drawLine(QPointF(radius * .12, drop), QPointF(radius * .62, drop))

    def _draw_offline(self, painter, radius):
        pen = QPen(QColor(C.TEXT_DIM), max(1.4, radius * .06))
        pen.setDashPattern([3, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0, 0), radius, radius)
