"""How long the assistant's on-screen pointer takes to reach a control."""
from __future__ import annotations

import math

# name -> (pixels per second, longest trip in seconds); None acts at once, with no pointer.
SPEEDS = {"Calm": (900, 1.2), "Normal": (2000, .6), "Fast": (5000, .25), "Instant": None}
DEFAULT = "Fast"
_SHORTEST = .08


def seconds(start, end, speed: str) -> float:
    """Travel time from `start` to `end`; 0 means do not wait."""
    pace = SPEEDS.get(speed, SPEEDS[DEFAULT])
    if pace is None:
        return 0.0
    per_second, longest = pace
    distance = math.dist(start, end) if start else per_second * longest
    return max(_SHORTEST, min(longest, distance / per_second))
