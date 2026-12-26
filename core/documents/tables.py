"""Looking at and reshaping a table (a list of rows, the first one the header), without pandas."""
from __future__ import annotations

import csv
import json
import re
import statistics
from pathlib import Path

from core.documents.extract import DocumentError

_NUMBER = re.compile(r"^\s*[-+]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?([eE][-+]?\d+)?\s*$")


def number(value) -> float | None:
    text = str(value).strip()
    if not text or not _NUMBER.match(text) or not any(c.isdigit() for c in text):
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def header(rows: list) -> list:
    """Column names, none empty and none twice."""
    names: list = []
    for index, name in enumerate(rows[0] if rows else [], 1):
        name = str(name).strip() or f"column {index}"
        base, again = name, 2
        while name in names:
            name, again = f"{base} ({again})", again + 1
        names.append(name)
    return names


def body(rows: list) -> list:
    width = len(rows[0]) if rows else 0
    return [(list(row) + [""] * width)[:width] for row in rows[1:]]


def column(rows: list, name: str) -> int:
    names = header(rows)
    wanted = str(name or "").strip().lower()
    for index, candidate in enumerate(names):
        if candidate.lower() == wanted:
            return index
    raise DocumentError(f"There is no column “{name}”. The columns are: {', '.join(names)}.")


def stats(rows: list) -> str:
    """Each column: how many are filled, and for numbers the range and average."""
    data, lines = body(rows), []
    lines.append(f"{len(data)} rows, {len(header(rows))} columns.")
    for index, name in enumerate(header(rows)):
        values = [row[index] for row in data if str(row[index]).strip()]
        numbers = [n for n in map(number, values) if n is not None]
        if values and len(numbers) == len(values):
            lines.append(f"{name}: {len(values)} numbers, from {min(numbers):g} to {max(numbers):g}, "
                         f"average {statistics.fmean(numbers):g}, median {statistics.median(numbers):g}, "
                         f"total {sum(numbers):g}")
        else:
            seen: dict = {}
            for value in values:
                seen[value] = seen.get(value, 0) + 1
            top = ", ".join(f"{v} ({n})" for v, n in sorted(seen.items(), key=lambda p: -p[1])[:3])
            lines.append(f"{name}: {len(values)} filled, {len(seen)} different" + (f"; most often {top}" if top else ""))
    return "\n".join(lines)


def filtered(rows: list, name: str, value: str, condition: str = "equals") -> list:
    index, value = column(rows, name), str(value)
    target = number(value)
    if condition in ("gt", "lt") and target is None:
        raise DocumentError(f"“{value}” is not a number.")

    def keeps(cell: str) -> bool:
        if condition == "contains":
            return value.lower() in cell.lower()
        found = number(cell)
        if condition == "gt":
            return found is not None and found > target
        if condition == "lt":
            return found is not None and found < target
        if condition == "equals":
            return found == target if found is not None and target is not None else cell.lower() == value.lower()
        raise DocumentError(f"Unknown condition “{condition}”. Use equals, contains, gt or lt.")

    return [header(rows)] + [row for row in body(rows) if keeps(str(row[index]))]


def sorted_by(rows: list, name: str, ascending: bool = True) -> list:
    index = column(rows, name)

    def key(row):
        found = number(row[index])
        return (0, found, "") if found is not None else (1, 0.0, str(row[index]).lower())

    filled = [r for r in body(rows) if str(r[index]).strip()]
    empty = [r for r in body(rows) if not str(r[index]).strip()]
    return [header(rows)] + sorted(filled, key=key, reverse=not ascending) + empty  # empty cells last


def preview(rows: list, limit: int = 30) -> str:
    shown = [" | ".join(str(c) for c in row) for row in [header(rows)] + body(rows)[:limit]]
    more = len(body(rows)) - limit
    return "\n".join(shown) + (f"\n… {more} more rows" if more > 0 else "")


def _harmless(value) -> str:
    """A cell a spreadsheet would run as a formula is written so that it only shows."""
    text = str(value)
    if text.startswith(("=", "@", "\t", "\r")) or (text.startswith(("+", "-")) and number(text) is None):
        return "'" + text
    return text


def write(rows: list, out: Path) -> Path:
    """Write as .csv, .xlsx or .json, by the name's ending."""
    kind = out.suffix.lower()
    if kind == ".csv":
        with out.open("x", newline="", encoding="utf-8-sig") as file:
            csv.writer(file).writerows([[_harmless(c) for c in row] for row in rows])
    elif kind == ".json":
        records = [dict(zip(header(rows), row)) for row in body(rows)]
        with out.open("x", encoding="utf-8") as file:
            json.dump(records, file, ensure_ascii=False, indent=2)
    elif kind == ".xlsx":
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        for r, row in enumerate(rows, 1):
            for c, value in enumerate(row, 1):
                found = number(value) if r > 1 else None
                keep_text = found is None or re.match(r"\s*[-+]?0\d", str(value))  # 007 stays 007
                cell = sheet.cell(r, c, str(value) if keep_text else found)
                if keep_text:
                    cell.data_type = "s"  # never a formula
        if out.exists():
            raise FileExistsError(out)
        book.save(out)
    else:
        raise DocumentError("A table can be saved as .csv, .xlsx or .json.")
    return out
