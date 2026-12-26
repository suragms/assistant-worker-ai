"""Save a report as Markdown or PDF, without ever replacing a file."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from core import file_safety

_IMAGE = re.compile(r"!\[")


def folder() -> Path:
    return Path.home() / "Documents" / "AssistantWorker"


def new_path(stem: str, suffix: str, where: Path | None = None) -> Path:
    """A file name that is free: the folder is made, nothing existing is named."""
    where = Path(where) if where else folder()
    where.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w\- ]+", "", stem).strip().replace(" ", "-")[:60] or "report"
    stem = f"{stem}-{datetime.now():%Y%m%d-%H%M%S}"
    target, number = where / f"{stem}{suffix}", 1
    while target.exists():
        number += 1
        target = where / f"{stem}-{number}{suffix}"
    return target


def inert(markdown: str) -> str:
    """Markdown that cannot make the renderer load anything: pictures become plain links."""
    return _IMAGE.sub("[", markdown)


def save(markdown: str, title: str, fmt: str = "md", where: Path | None = None) -> Path:
    fmt = str(fmt or "md").lower().lstrip(".")
    fmt = "md" if fmt == "markdown" else fmt
    if fmt not in ("md", "pdf", "pptx"):
        raise ValueError("A report can be saved as Markdown (md), PDF or PowerPoint (pptx).")
    target = new_path(title, f".{fmt}", where)
    if file_safety.is_secret(target):
        raise ValueError(file_safety.SECRET_REFUSAL)
    if fmt == "md":
        with target.open("x", encoding="utf-8") as file:
            file.write(markdown)
    elif fmt == "pdf":
        _pdf(markdown, title, target)
    else:
        _pptx(markdown, title, target)
    return target


PER_SLIDE = 6


def _outline(markdown: str, title: str) -> tuple:
    """(title, lines under it, [(heading, points)]) from # and ## headings, lists and paragraphs."""
    top, under, slides = title, [], []  # type: str, list, list
    for line in markdown.splitlines():
        text = line.strip()
        if not text or set(text) <= set("-=*_|: "):
            continue
        heading = re.match(r"(#{1,6})\s+(.*)", text)
        clean = re.sub(r"[*_`]{1,3}|^[-+*>]\s+|^\d+[.)]\s+", "", heading[2] if heading else text).strip()
        if heading and len(heading[1]) == 1 and not slides:
            top = clean
        elif heading:
            slides.append((clean, []))
        elif slides:
            slides[-1][1].append(clean)
        else:
            under.append(clean)
    return top, under, slides


def _pptx(markdown: str, title: str, target: Path) -> None:
    from pptx import Presentation
    deck = Presentation()
    top, under, slides = _outline(inert(markdown), title)
    first = deck.slides.add_slide(deck.slide_layouts[0])
    first.shapes.title.text = top[:120]
    first.placeholders[1].text = "\n".join(under[:4])[:400]
    for heading, points in slides:
        for start in range(0, max(1, len(points)), PER_SLIDE):  # a long list continues on the next slide
            slide = deck.slides.add_slide(deck.slide_layouts[1])
            slide.shapes.title.text = heading[:120]
            body = slide.placeholders[1].text_frame
            body.word_wrap = True
            body.text = "\n".join(point[:300] for point in points[start:start + PER_SLIDE])
    deck.save(str(target))


def _pdf(markdown: str, title: str, target: Path) -> None:
    from PyQt6.QtCore import QMarginsF
    from PyQt6.QtGui import QFont, QGuiApplication, QPageLayout, QPageSize, QPdfWriter, QTextDocument
    if QGuiApplication.instance() is None:
        raise ValueError("A PDF can only be made while the app window is running. Save as Markdown instead.")
    writer = QPdfWriter(str(target))
    writer.setTitle(title)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(18, 18, 18, 18), QPageLayout.Unit.Millimeter)
    document = QTextDocument()
    document.setDefaultFont(QFont("Segoe UI", 10))
    features = QTextDocument.MarkdownFeature
    # Raw HTML in the text is shown as text: a web page quoted in a report cannot load local files.
    document.setMarkdown(inert(markdown), features.MarkdownDialectGitHub | features.MarkdownNoHTML)
    document.print(writer)
    if not target.is_file() or target.stat().st_size == 0:
        raise ValueError("The PDF could not be written.")
