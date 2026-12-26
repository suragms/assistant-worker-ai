"""Questions, summaries and comparisons over documents, with quotes that are checked.

The model is shown numbered passages and must quote them. A quote that is not in its passage
is thrown away, and an answer left with none is reported as not confirmed by the documents.
"""
from __future__ import annotations

import difflib
import io

from core import llm_task, untrusted
from core.documents import extract
from core.knowledge.text import Index, quoted_in

PASSAGE = 1200
TOP = 8
CHUNK = 24_000
MAX_CHUNKS = 8


def passages(documents: list) -> list:
    """(document name, where, text) pieces small enough to quote from."""
    out = []
    for document in documents:
        for section in document.sections:
            text = section.text.strip()
            for start in range(0, len(text), PASSAGE - 150):
                piece = text[start:start + PASSAGE]
                if piece.strip():
                    out.append((document.name, section.where, piece))
                if start + PASSAGE >= len(text):
                    break
    return out


def search(documents: list, query: str, limit: int = TOP) -> list:
    pieces = passages(documents)
    found = Index([f"{name} {where} {text}" for name, where, text in pieces]).search(query, limit)
    return [pieces[i] for i, _ in found]


def ask(documents: list, question: str, cancelled=lambda: False) -> dict:
    """{"answer", "quotes": [(file, where, quote)], "verified": bool, "by"}."""
    found = search(documents, question) or passages(documents)[:TOP]
    if not found:
        return {"answer": "The documents hold no text to answer from.", "quotes": [], "verified": False, "by": ""}
    shown = "\n\n".join(untrusted.wrap(f"Passage {i}: {name}, {where}\n{text}", "a document")
                        for i, (name, where, text) in enumerate(found, 1))
    reply, by = llm_task.ask_json(
        f"{shown}\n\nQuestion: {question}\n\nAnswer only from the passages. If they do not answer it, say so. "
        'Return {"answer": "...", "quotes": [{"passage": 1, "text": "words copied exactly from that passage"}]}.',
        cancelled=cancelled)
    reply = reply if isinstance(reply, dict) else {}
    quotes = []
    for item in reply.get("quotes") or []:
        try:
            name, where, text = found[int(item["passage"]) - 1]
            quote = " ".join(str(item["text"]).split())
        except (KeyError, IndexError, ValueError, TypeError):
            continue
        if int(item["passage"]) >= 1 and quoted_in(quote, text):
            quotes.append((name, where, quote))
    return {"answer": str(reply.get("answer") or "No answer.").strip(), "quotes": quotes,
            "verified": bool(quotes), "by": by}


def describe(result: dict) -> str:
    lines = [result["answer"]]
    if result["quotes"]:
        lines.append("\nFound in:")
        lines += [f"- {name}, {where}: “{quote}”" for name, where, quote in result["quotes"]]
    elif result["by"]:
        lines.append("\nNo quote from the documents could be confirmed for this answer, so treat it as unverified.")
    if result["by"]:
        lines.append(f"(Answered by {result['by']}.)")
    return "\n".join(lines)


def summarize(document, instruction: str = "", cancelled=lambda: False, progress=lambda text: None) -> str:
    text = document.text
    if not text.strip():
        return " ".join(document.notes) or "The document holds no text."
    task = instruction or "Summarize it: the main points, decisions, figures and dates."
    chunks = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)]
    notes = list(document.notes)
    if len(chunks) > MAX_CHUNKS:
        notes.append(f"Only the first {MAX_CHUNKS} of {len(chunks)} parts were summarised.")
        chunks = chunks[:MAX_CHUNKS]
    if len(chunks) == 1:
        answer = llm_task.ask(f"{untrusted.wrap(chunks[0], document.name)}\n\n{task}", cancelled=cancelled)
    else:
        parts = []
        for number, chunk in enumerate(chunks, 1):
            progress(f"Reading part {number} of {len(chunks)}")
            parts.append(llm_task.ask(f"{untrusted.wrap(chunk, document.name)}\n\nNote the key points of this part.",
                                      cancelled=cancelled).text)
        joined = untrusted.wrap("\n\n".join(parts), "notes on each part")
        answer = llm_task.ask(f"{joined}\n\nThese are notes on the parts of one document, in order. {task}",
                              cancelled=cancelled)
    return "\n\n".join([answer.text, *notes, f"(Summarised by {answer.by}.)"])


def differences(first, second) -> dict:
    """What changed from `first` to `second`, worked out line by line, without the AI."""
    a = [" ".join(line.split()) for line in first.text.splitlines() if line.strip()]
    b = [" ".join(line.split()) for line in second.text.splitlines() if line.strip()]
    added, removed = [], []
    for tag, a1, a2, b1, b2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            removed += a[a1:a2]
            added += b[b1:b2]
    same = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a or b else 1.0
    return {"added": added, "removed": removed, "similarity": same}


def compare(first, second, cancelled=lambda: False, explain: bool = True) -> str:
    changed = differences(first, second)
    out = io.StringIO()
    out.write(f"{first.name} and {second.name}: {changed['similarity']:.0%} of the lines are the same.\n")
    for label, lines in (("Only in " + first.name, changed["removed"]), ("Only in " + second.name, changed["added"])):
        if lines:
            out.write(f"\n{label} ({len(lines)} lines):\n")
            out.writelines(f"  {line[:200]}\n" for line in lines[:20])
    if not changed["added"] and not changed["removed"]:
        out.write("The text is the same.")
    elif explain:
        material = untrusted.wrap(out.getvalue()[:CHUNK], "the differences between two documents")
        answer = llm_task.ask(f"{material}\n\nSay in a few sentences what the important differences are.",
                              cancelled=cancelled)
        out.write(f"\nWhat matters ({answer.by}): {answer.text}")
    return out.getvalue().strip()


def read_picture(path) -> str:
    """The text in a picture, read by the chosen AI."""
    from PIL import Image
    with Image.open(path) as picture:
        picture = picture.convert("RGB")
        picture.thumbnail((2000, 2000))
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=90)
    return llm_task.ask("Copy out all the text in this picture exactly, keeping its lines. Text only. If there is "
                        "none, say: no text.", image=buffer.getvalue()).text


def open_listed(name: str):
    from core.documents import library
    return library.open_document(name, ocr=read_picture)


DocumentError = extract.DocumentError
