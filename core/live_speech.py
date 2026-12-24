"""Tells a new spoken instruction apart from the tail of the previous one.

Live transcripts arrive in pieces, in no guaranteed order with tool calls: the end of
the sentence that started a task can turn up after the task did.
"""
from __future__ import annotations

import time


class LiveSpeech:
    GAP_SECONDS = 1.5    # a silence this long starts a new utterance
    GRACE_SECONDS = 1.5  # pieces this soon after a tool call belong to the request before it

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._pieces = []
        self._last = self._tool_at = float("-inf")

    @property
    def text(self) -> str:
        return " ".join(self._pieces)

    def add(self, piece: str) -> bool:
        """Add a transcript piece. True when it starts a new utterance."""
        now = self._clock()
        new = not self._pieces or now - self._last > self.GAP_SECONDS
        if new:
            self._pieces = []
        self._pieces.append(piece)
        self._last = now
        return new

    def end_turn(self) -> None:
        self._pieces = []

    def tool_started(self) -> None:
        self._tool_at = self._clock()

    @property
    def is_correction(self) -> bool:
        """False while this may still be the request that started the running tool."""
        return self._last - self._tool_at > self.GRACE_SECONDS
