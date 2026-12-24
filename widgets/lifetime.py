"""Undo a subscription when the widget that made it goes away."""
from __future__ import annotations

import weakref


def when_gone(widget, undo, *args) -> None:
    """Call `undo(*args)` once, whether Qt deletes `widget` or Python frees it.

    A plain function connected to `destroyed` is not safe: the garbage collector can
    empty the function before it deletes the widget, and calling it then crashes Python.
    `args` must not refer to the widget, or it is never freed.
    """
    widget.destroyed.connect(weakref.finalize(widget, undo, *args))
