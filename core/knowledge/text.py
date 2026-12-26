"""Words, ranking, duplicate and quote checks. No model and no network."""
from __future__ import annotations

import math
import re
from collections import Counter

_WORD = re.compile(r"\w+", re.UNICODE)
STOP = frozenset("a an and are as at be but by can do does for from has have how i if in into is it its me my of "
                 "on or our so that the their them then there these they this to was we were what when where which "
                 "who why will with you your about did any some would could should".split())
_PLAIN = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
                        "\u00a0": " ", "\u2026": "..."})


def words(text: str) -> list:
    """The words that carry meaning, lower-cased, a plural "s" taken off."""
    out = []
    for word in _WORD.findall(str(text).lower()):
        if word in STOP:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return out


class Index:
    """BM25 over short texts."""

    K1, B = 1.5, 0.75

    def __init__(self, texts):
        self.docs = [Counter(words(text)) for text in texts]
        self.lengths = [sum(doc.values()) for doc in self.docs]
        self.average = (sum(self.lengths) / len(self.lengths)) if self.docs else 0.0
        self.holding = Counter(word for doc in self.docs for word in doc)

    def scores(self, query: str) -> list:
        asked = set(words(query))
        out = []
        for doc, length in zip(self.docs, self.lengths):
            score = 0.0
            for word in asked & doc.keys():
                rarity = math.log(1 + (len(self.docs) - self.holding[word] + 0.5) / (self.holding[word] + 0.5))
                often = doc[word]
                score += rarity * often * (self.K1 + 1) / (
                    often + self.K1 * (1 - self.B + self.B * length / (self.average or 1)))
            out.append(score)
        return out

    def search(self, query: str, limit: int = 8) -> list:
        """(position, score) of the best matches, best first."""
        ranked = sorted(((i, s) for i, s in enumerate(self.scores(query)) if s > 0), key=lambda p: -p[1])
        return ranked[:limit]


def _squash(text: str) -> str:
    return " ".join(_WORD.findall(str(text).translate(_PLAIN).lower()))


def quoted_in(quote: str, source: str, *, at_least: int = 4) -> bool:
    """True when `source` really says `quote`: the same words in the same order.

    Punctuation, case and line breaks are not compared. A quote shorter than
    `at_least` words proves nothing and is not accepted.
    """
    said = _squash(quote)
    return len(said.split()) >= at_least and f" {said} " in f" {_squash(source)} "


def shingles(text: str, size: int = 5) -> set:
    tokens = _squash(text).split()
    if len(tokens) < size:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i:i + size]) for i in range(len(tokens) - size + 1)}


def similarity(a: str, b: str) -> float:
    """1.0 for the same text, 0.0 for nothing in common (Jaccard over word runs)."""
    first, second = shingles(a), shingles(b)
    if not first or not second:
        return 0.0
    return len(first & second) / len(first | second)


def excerpt(text: str, query: str, size: int = 400) -> str:
    """The stretch of `text` that holds most of the query's words."""
    text = " ".join(str(text).split())
    if len(text) <= size:
        return text
    asked = set(words(query))
    best, where = -1, 0
    for start in range(0, len(text) - size + 1, max(1, size // 4)):
        held = len(asked & set(words(text[start:start + size])))
        if held > best:
            best, where = held, start
    return ("…" if where else "") + text[where:where + size].strip() + ("…" if where + size < len(text) else "")
