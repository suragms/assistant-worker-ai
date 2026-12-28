"""The user's documents: add, search, ask, summarise, compare, tables and export."""
from __future__ import annotations

from core.documents import answers, export, library, tables
from core.documents.extract import DocumentError
from core.providers.base import ProviderError
from core.untrusted import Failed


_found: dict = {}  # the last meeting looked at, so that what is added is what was shown


def _meeting(action: str, name: str, content: str) -> str:
    from core import meetings
    try:
        if action == "meeting" or name or content:
            _found.clear()
            _found.update(meetings.extract(content or library.open_document(name).text))
        if not _found:
            return "Give me the meeting transcript first."
        return meetings.describe(_found) if action == "meeting" else meetings.offer_tasks(_found)
    except meetings.MeetingError as error:
        return Failed(str(error))


def handle(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "list")
    name = str(parameters.get("file") or "").strip()
    query = str(parameters.get("query") or "").strip()
    try:
        if action == "present":
            content = str(parameters.get("content") or "").strip()
            if not content:
                return "Say what the slides should hold, as an outline."
            saved = export.save(content, str(parameters.get("title") or "Presentation"), "pptx")
            _shown(player, "Presentation", content)
            return f"Saved: {saved}. Check it before sharing; nothing was sent anywhere."
        if action in ("meeting", "meeting_tasks"):
            return _meeting(action, name, str(parameters.get("content") or ""))
        if action == "add":
            entry = library.add(name)
            return f"Added {entry['name']} to the document list."
        if action == "remove":
            return ("Taken off the list; the file stays." if library.remove(name)
                    else f"{name} is not on the document list.")
        if action == "list":
            listed = library.entries()
            return "\n".join(f"{e['name']} — {e['path']}" for e in listed[:30]) or "The document list is empty."
        if action == "latest":
            found = library.latest(parameters.get("folder") or None, query)
            return f"The newest matching document is {found}" if found else "No matching document was found."
        if name.casefold().startswith("latest "):
            name = str(library.latest(parameters.get("folder") or None, name[7:]) or "")
            if not name:
                return Failed("No matching document was found.")
        if action in ("search", "ask"):
            if not query:
                return "Say what to look for."
            names = [name] if name else [e["path"] for e in library.entries()[:20]]
            if not names:
                return "No documents to search. Name a file or add one first."
            documents, unread = _open_all(names)
            if not documents:
                return Failed("\n".join(unread))
            if action == "search":
                found = answers.search(documents, query)
                text = "\n\n".join(f"{doc}, {where}: {piece[:400]}" for doc, where, piece in found) \
                    or "Nothing in the documents matches."
            else:
                text = answers.describe(answers.ask(documents, query))
            return _shown(player, f"Documents: {query[:60]}", "\n\n".join([text, *unread]))
        if not name:
            return "Name the file."
        document = answers.open_listed(name)
        if action == "read":
            return "\n".join([document.text[:6000], *document.notes]) or "No text."
        if action == "summarize":
            return _shown(player, f"Summary: {document.name}", answers.summarize(document, query))
        if action == "compare":
            other = str(parameters.get("other_file") or "")
            if not other:
                return "Name the second file."
            return _shown(player, "Comparison", answers.compare(document, answers.open_listed(other)))
        if action in ("tables", "export_table"):
            if not document.tables:
                return Failed(f"No table was found in {document.name}.")
            number = max(1, int(parameters.get("table") or 1))
            if number > len(document.tables):
                return f"There are {len(document.tables)} tables in {document.name}."
            table = document.tables[number - 1]
            if action == "tables":
                listed = "\n".join(f"{i}. {t.where}: {len(t.rows) - 1} rows" for i, t in enumerate(document.tables, 1))
                return _shown(player, f"Tables: {document.name}", f"{listed}\n\n{tables.preview(table.rows)}")
            fmt = str(parameters.get("format") or "csv").lower().lstrip(".")
            out = export.new_path(f"{document.path.stem}-table{number}", f".{fmt}")
            return f"Saved: {tables.write(table.rows, out)}"
        return f"Unknown action: {action}"
    except (DocumentError, ProviderError) as error:
        return Failed(error)
    except (OSError, ValueError) as error:
        return Failed(f"That did not work: {error}")


def _open_all(names: list) -> tuple:
    documents, unread = [], []
    for name in names:
        try:
            documents.append(library.open_document(name))
        except DocumentError as error:
            unread.append(f"Not read: {error}")
    return documents, unread


def _shown(player, title: str, text: str) -> str:
    show = getattr(player, "show_content", None)
    if show:
        show(title, text[:4000])
    return text[:8000]


TOOL = {
    "name": "documents",
    "description": ("Work with documents (PDF, Word, Excel, CSV, text, Markdown, JSON, pictures): keep a list of "
                    "them, find the newest one, search, answer questions with quotes, summarise, compare two, "
                    "list and export tables, and save an outline as a PowerPoint presentation."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["add", "list", "remove", "latest", "read", "search", "ask",
                                                  "summarize", "compare", "tables", "export_table", "present", "meeting", "meeting_tasks"]},
            "title": {"type": "STRING", "description": "For present: the presentation's title"},
            "content": {"type": "STRING", "description": "For present: the outline; # title, ## per slide, - points"},
            "file": {"type": "STRING", "description": "Full path, or the name of a listed document"},
            "other_file": {"type": "STRING", "description": "For compare: the second document"},
            "query": {"type": "STRING", "description": "The question, the words to find, or what the summary should cover"},
            "folder": {"type": "STRING", "description": "For latest: where to look (default: Documents)"},
            "table": {"type": "INTEGER", "description": "Which table, from 1"},
            "format": {"type": "STRING", "enum": ["csv", "xlsx", "json"], "description": "For export_table"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
