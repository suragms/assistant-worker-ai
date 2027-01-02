"""Markdown in the conversation, drawn without changing the text.

Marks such as ** and ``` are made invisible and the words between them formatted, so copying a
message still gives exactly what the assistant wrote. Code is highlighted with Pygments.
"""
from __future__ import annotations

import re

from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor

from theme import C

MONO = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Noto Sans Malayalam"]
_FENCE = re.compile(r"(?<![^\n\u2028])(```|~~~)[ \t]*([\w+#.-]*)[^\n\u2028]*(?:\n|\u2028)(.*?)(?:(?:\n|\u2028)\1[ \t]*(?=\n|\u2028|\Z)|\Z)",
                    re.DOTALL)
_INLINE = (("code", re.compile(r"`([^`\u2028]+)`")), ("bold", re.compile(r"\*\*([^*\u2028]+)\*\*")),
           ("italic", re.compile(r"(?<![\w*])\*([^*\s\u2028][^*\u2028]*)\*(?![\w*])")))
_HEADING = re.compile(r"(?:(?<=\u2028)|^)(#{1,4}) [^\u2028]+")


def _lines(text: str) -> str:
    return text.replace("\u2028", "\n")


def _hidden() -> QTextCharFormat:
    style = QTextCharFormat()
    style.setForeground(QColor(0, 0, 0, 0))
    style.setFontPointSize(1)
    return style


def _code() -> QTextCharFormat:
    style = QTextCharFormat()
    style.setFontFamilies(MONO)
    style.setFontFixedPitch(True)
    style.setBackground(QColor(C.PANEL2))
    return style


def _apply(block, start: int, end: int, style: QTextCharFormat) -> None:
    if end <= start:
        return
    # Positions count UTF-16 units in Qt; Python counts code points.
    text = block.text()
    first = block.position() + len(text[:start].encode("utf-16-le")) // 2
    last = block.position() + len(text[:end].encode("utf-16-le")) // 2
    cursor = QTextCursor(block)
    cursor.setPosition(first)
    cursor.setPosition(last, QTextCursor.MoveMode.KeepAnchor)
    cursor.mergeCharFormat(style)


def _colours() -> dict:
    from pygments.token import Token
    return {Token.Keyword: C.PRI, Token.String: C.GREEN, Token.Comment: C.TEXT_DIM, Token.Number: C.ACC,
            Token.Name.Function: C.CYAN, Token.Name.Class: C.CYAN, Token.Name.Builtin: C.ACC2}


def _highlight(block, code: str, language: str, offset: int) -> None:
    try:
        from pygments.lexers import get_lexer_by_name
        from pygments.util import ClassNotFound
    except ImportError:
        return
    try:
        lexer = get_lexer_by_name(language or "text", stripnl=False, ensurenl=False)
    except ClassNotFound:
        return
    colours = _colours()
    for position, token, value in lexer.get_tokens_unprocessed(code):
        colour = next((c for kind, c in colours.items() if token in kind), None)
        if colour:
            style = QTextCharFormat()
            style.setForeground(QColor(colour))
            _apply(block, offset + position, offset + position + len(value), style)


def decorate(block) -> None:
    text = block.text()
    fenced = []
    for found in _FENCE.finditer(text):
        fenced.append((found.start(), found.end()))
        _apply(block, found.start(), found.end(), _code())
        _apply(block, found.start(), found.start(3), _hidden())
        _apply(block, found.end(3), found.end(), _hidden())
        _highlight(block, _lines(found.group(3)), found.group(2), found.start(3))

    def free(start):
        return not any(a <= start < b for a, b in fenced)

    for found in _HEADING.finditer(text):
        if free(found.start()):
            style = QTextCharFormat()
            style.setFontWeight(QFont.Weight.Bold)
            style.setFontPointSize(13)
            _apply(block, found.start(), found.end(), style)
            _apply(block, found.start(1), found.end(1) + 1, _hidden())
    for kind, pattern in _INLINE:
        for found in pattern.finditer(text):
            if not free(found.start()):
                continue
            style = _code() if kind == "code" else QTextCharFormat()
            if kind == "bold":
                style.setFontWeight(QFont.Weight.Bold)
            elif kind == "italic":
                style.setFontItalic(True)
            _apply(block, found.start(1), found.end(1), style)
            _apply(block, found.start(), found.start(1), _hidden())
            _apply(block, found.end(1), found.end(), _hidden())


def code_blocks(text: str) -> list:
    """The code of each fenced block, for "Copy code"."""
    return [found.group(3) for found in _FENCE.finditer(text.replace("\u2028", "\n"))]
