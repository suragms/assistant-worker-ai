"""One switch for "Reduce motion" and one short-animation helper.

Only QtCore is used. Every animation here ends by itself, so nothing keeps a timer
alive while a surface is at rest or hidden.
"""
from __future__ import annotations

import time

from PyQt6.QtCore import QEasingCurve, QVariantAnimation

_reduced = False


def set_reduced(enabled) -> None:
    global _reduced
    _reduced = bool(enabled)


def reduced() -> bool:
    return _reduced


def _frame_gap() -> float:
    """Seconds between frames that the current performance profile allows."""
    try:
        from core.resource_governor import get_resource_governor
        return 1 / max(1, get_resource_governor().get_effective_policy().animation_fps_active)
    except Exception:
        return 1 / 30


def between(a, b, amount):
    """The value `amount` of the way from `a` to `b`."""
    return a + (b - a) * amount


def part(value, start, end):
    """How far `value` has come on its way from `start` to `end`, 0 … 1."""
    return max(0.0, min(1.0, (value - start) / (end - start)))


def animate(owner, milliseconds, step, done=None, linear=False):
    """Call `step(0.0 … 1.0)` over time, then `done()`.

    With reduced motion the end state is applied at once and None is returned.
    """
    if _reduced:
        step(1.0)
        if done:
            done()
        return None
    animation = QVariantAnimation(owner)
    animation.setDuration(int(milliseconds))
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.Type.Linear if linear else QEasingCurve.Type.OutCubic)
    gap, last = _frame_gap() * .8, [0.0]

    def changed(value):
        now = time.monotonic()
        if value >= 1.0 or now - last[0] >= gap:
            last[0] = now
            step(float(value))

    animation.valueChanged.connect(changed)
    if done:
        animation.finished.connect(done)
    animation.finished.connect(animation.deleteLater)
    animation.start()
    return animation


def stop(animation) -> None:
    """Stop without running `done`, and release the animation."""
    try:
        if animation is not None:
            animation.blockSignals(True)
            animation.stop()
            animation.deleteLater()
    except RuntimeError:
        pass  # it ended by itself and is gone already
