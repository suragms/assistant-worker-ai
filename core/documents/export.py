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
    if fmt not in ("md", "pdf"):
        raise ValueError("A report can be saved as Markdown (md) or PDF.")
    target = new_path(title, f".{fmt}", where)
    if file_safety.is_secret(target):
        raise ValueError(file_safety.SECRET_REFUSAL)
    if fmt == "md":
        with target.open("x", encoding="utf-8") as file:
            file.write(markdown)
    else:
        _pdf(markdown, title, target)
    return target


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
