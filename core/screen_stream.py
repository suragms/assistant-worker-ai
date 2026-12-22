"""Occasional screen pictures for a live session: only on request, only on change.

Capture goes through ScreenContextEngine, so sharing scope, excluded windows and
protected fields apply exactly as they do to a single requested picture.
"""
from __future__ import annotations

import logging

from core.screen_change_detector import ScreenChangeDetector
from core.screen_context import ScreenScope

logger = logging.getLogger("assistant.stream")


class ScreenStream:
    MIN_INTERVAL = 1.0  # the Live API accepts at most one picture per second

    def __init__(self, screen):
        self.screen = screen
        self.enabled = False  # separate opt-in; sharing alone never streams
        self.detector = ScreenChangeDetector()
        self._generation = None

    def interval(self, policy) -> float:
        return max(self.MIN_INTERVAL, policy.observation_interval_ms / 1000)

    def next_frame(self):
        """Return (jpeg_bytes, generation) for a changed screen, else None."""
        if not self.enabled or self.screen.scope != ScreenScope.WINDOW:
            self.detector.reset()
            return None
        generation = self.screen.generation
        if generation != self._generation:
            self._generation = generation
            self.detector.reset()
        try:
            context = self.screen.observe(screenshot=True)
        except Exception as exc:  # protected window, window closed, capture refused
            logger.debug("No frame: %s", exc)
            return None
        if not context.screenshot or generation != self.screen.generation:
            return None
        changed, _ = self.detector.check_change(context.screenshot)
        return (context.screenshot, generation) if changed else None
