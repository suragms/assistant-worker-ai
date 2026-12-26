"""Text and tables out of a file, each piece saying where in the file it is.

Files that hold keys are never opened. Very large files and archives that unpack to
something enormous are refused rather than half read without saying so.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from core import file_safety

MAX_BYTES = 50 * 1024 * 1024
MAX_UNPACKED = 300 * 1024 * 1024
MAX_PAGES = 500
MAX_ROWS = 20_000
MAX_CHARS = 2_000_000

IMAGES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
TEXT = {".txt", ".md", ".markdown", ".rst", ".log", ".html", ".htm", ".xml", ".yaml", ".yml", ".toml", ".ini",
        ".py", ".js", ".ts", ".java", ".c", ".cpp", ".cs", ".go", ".rs", ".sql", ".css", ".sh", ".ps1"}
KINDS = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".xlsm": "xlsx", ".pptx": "pptx", ".csv": "csv",
         ".tsv": "csv", ".json": "json", **{suffix: "text" for suffix in TEXT}, **{suffix: "image" for suffix in IMAGES}}


class DocumentError(ValueError):
    """Why a file could not be read, in words for the user."""


@dataclass
class Section:
    where: str  # "page 3", "sheet Sales", "Introduction"
    text: str


@dataclass
class Table:
    where: str
    rows: list  # the first row is the header


@dataclass
class Document:
    path: Path
    kind: str
    sections: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    notes: list = field(default_factory=list)  # what was left out, or how it was read

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def text(self) -> str:
        return "\n\n".join(s.text for s in self.sections if s.text.strip())


def checked(path) -> Path:
    """The file as a full path, when it may be read."""
    path = Path(str(path or "").strip().strip('"')).expanduser()
    if not str(path) or str(path) == ".":
        raise DocumentError("No file was named.")
    if file_safety.is_secret(path):
        raise DocumentError(file_safety.SECRET_REFUSAL)
    if not path.is_file():
        raise DocumentError(f"There is no file at {path}.")
    if path.stat().st_size > MAX_BYTES:
        raise DocumentError(f"{path.name} is larger than {MAX_BYTES // 1024 // 1024} MB.")
    return path.resolve()


def read(path, *, ocr=None) -> Document:
    """Read a document. `ocr(path) -> text` is used for pictures; without it they are refused."""
    path = checked(path)
    kind = KINDS.get(path.suffix.lower())
    if kind is None:
        raise DocumentError(f"Files of type {path.suffix or '(none)'} cannot be read as documents.")
    document = Document(path, kind)
    try:
        if kind in ("docx", "xlsx", "pptx"):
            _check_unpacked(path)
        if kind == "image":
            if ocr is None:
                raise DocumentError("Reading the text in a picture needs the AI provider.")
            document.sections = [Section("picture", ocr(path))]
            document.notes.append("The text was read from the picture by the AI and may contain mistakes.")
        else:
            {"pdf": _pdf, "docx": _docx, "xlsx": _xlsx, "pptx": _pptx, "csv": _csv, "json": _json,
             "text": _plain}[kind](document)
    except DocumentError:
        raise
    except ImportError as error:
        raise DocumentError(f"The reader for {path.suffix} files is not installed ({error.name}).") from None
    except Exception as error:  # a damaged or locked file must give a sentence, not a traceback
        raise DocumentError(f"{path.name} could not be read. It may be damaged or password protected "
                            f"({type(error).__name__}).") from None
    _limit(document)
    if not document.text.strip() and not document.tables:
        document.notes.append("No text was found. A scanned PDF holds pictures of pages, not text.")
    return document


def _check_unpacked(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
            raise DocumentError(f"{path.name} unpacks to far more than a document would. It was not opened.")


def _limit(document: Document) -> None:
    left = MAX_CHARS
    for index, section in enumerate(document.sections):
        if len(section.text) > left:
            section.text = section.text[:left]
            del document.sections[index + 1:]
            document.notes.append("The file is very long; only the first part was read.")
            return
        left -= len(section.text)


def _cell(value) -> str:
    return "" if value is None else str(value).strip()


def _pdf(document: Document) -> None:
    import pdfplumber
    with pdfplumber.open(document.path) as pdf:
        for number, page in enumerate(pdf.pages[:MAX_PAGES], 1):
            document.sections.append(Section(f"page {number}", page.extract_text() or ""))
            for table in page.extract_tables():
                rows = [[_cell(c) for c in row] for row in table if any(_cell(c) for c in row)]
                if len(rows) > 1:
                    document.tables.append(Table(f"page {number}", rows))
        if len(pdf.pages) > MAX_PAGES:
            document.notes.append(f"Only the first {MAX_PAGES} of {len(pdf.pages)} pages were read.")


def _docx(document: Document) -> None:
    from docx import Document as Word
    word = Word(str(document.path))
    where, lines = "start", []
    for paragraph in word.paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        if paragraph.style is not None and paragraph.style.name.startswith(("Heading", "Title")):
            if lines:
                document.sections.append(Section(where, "\n".join(lines)))
            where, lines = text[:80], [text]
        else:
            lines.append(text)
    if lines:
        document.sections.append(Section(where, "\n".join(lines)))
    for number, table in enumerate(word.tables, 1):
        rows = [[_cell(c.text) for c in row.cells] for row in table.rows[:MAX_ROWS]]
        if rows:
            document.tables.append(Table(f"table {number}", rows))
            document.sections.append(Section(f"table {number}", _as_lines(rows)))


def _as_lines(rows: list) -> str:
    return "\n".join(" | ".join(row) for row in rows)


def _add_table(document: Document, where: str, rows: list, cut: bool) -> None:
    while rows and not any(rows[-1]):
        rows.pop()
    if not rows:
        return
    document.tables.append(Table(where, rows))
    document.sections.append(Section(where, _as_lines(rows)))
    if cut:
        document.notes.append(f"{where}: only the first {MAX_ROWS} rows were read.")


def _xlsx(document: Document) -> None:
    from openpyxl import load_workbook
    book = load_workbook(document.path, read_only=True, data_only=True)
    try:
        for sheet in book.worksheets:
            rows, cut = [], False
            for row in sheet.iter_rows(values_only=True):
                if len(rows) > MAX_ROWS:
                    cut = True
                    break
                rows.append([_cell(c) for c in row])
            _add_table(document, f"sheet {sheet.title}", rows, cut)
    finally:
        book.close()


def _decoded(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data[:4096]:
        raise DocumentError(f"{path.name} is not a text file.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # what Excel on Windows writes


def _csv(document: Document) -> None:
    text = _decoded(document.path)
    if document.path.suffix.lower() == ".tsv":
        delimiter = "\t"
    else:
        first = text.split("\n", 1)[0]
        delimiter = max(",;\t|", key=first.count) if any(d in first for d in ",;\t|") else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows, cut = [], False
    for row in reader:
        if len(rows) > MAX_ROWS:
            cut = True
            break
        rows.append([c.strip() for c in row])
    _add_table(document, "table", rows, cut)


def _json(document: Document) -> None:
    text = _decoded(document.path)
    try:
        data = json.loads(text)
    except ValueError as error:
        raise DocumentError(f"{document.name} is not valid JSON: {error}") from None
    records = data if isinstance(data, list) else None
    if records and all(isinstance(item, dict) for item in records):
        header = list(dict.fromkeys(key for item in records[:MAX_ROWS] for key in item))
        rows = [header] + [[_cell(json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                            for v in (item.get(key) for key in header)] for item in records[:MAX_ROWS]]
        document.tables.append(Table("records", rows))
    document.sections.append(Section("content", json.dumps(data, indent=2, ensure_ascii=False)))


def _pptx(document: Document) -> None:
    from pptx import Presentation
    for number, slide in enumerate(Presentation(str(document.path)).slides, 1):
        texts = [shape.text_frame.text for shape in slide.shapes if shape.has_text_frame]
        document.sections.append(Section(f"slide {number}", "\n".join(t for t in texts if t.strip())))


def _plain(document: Document) -> None:
    text = _decoded(document.path)
    if document.path.suffix.lower() in (".md", ".markdown"):
        where, lines = "start", []
        for line in text.splitlines():
            if line.startswith("#") and lines:
                document.sections.append(Section(where, "\n".join(lines)))
                lines = []
            if line.startswith("#"):
                where = line.lstrip("# ").strip()[:80] or where
            lines.append(line)
        document.sections.append(Section(where, "\n".join(lines)))
        return
    lines = text.splitlines()
    for start in range(0, len(lines), 80):
        document.sections.append(Section(f"lines {start + 1}-{min(start + 80, len(lines))}",
                                         "\n".join(lines[start:start + 80])))
