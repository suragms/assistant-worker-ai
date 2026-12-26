"""Cut a reply that is still being written into pieces worth speaking.

The first sentence goes at once, so speech starts early. After that, pieces are longer,
so the voice does not pause between every sentence.
"""
from __future__ import annotations

import re

_END = re.compile(r"[.!?…。！？](?=\s)|\n")
FIRST, LATER = 12, 240


class Sentences:
    def __init__(self, speak):
        self.speak = speak
        self.text = ""  # everything fed
        self._waiting = ""
        self._spoken_any = False

    def feed(self, piece: str) -> None:
        self.text += piece
        self._waiting += piece
        least = LATER if self._spoken_any else FIRST
        ends = [m.end() for m in _END.finditer(self._waiting) if m.end() >= least]
        if ends:
            cut = ends[-1] if self._spoken_any else ends[0]
            self._say(self._waiting[:cut])
            self._waiting = self._waiting[cut:]

    def finish(self) -> None:
        self._say(self._waiting)
        self._waiting = ""

    def _say(self, part: str) -> None:
        if part.strip():
            self._spoken_any = True
            self.speak(part.strip())
