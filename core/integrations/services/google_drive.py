"""Google Drive: find, read, and organize files. Removing puts a file in Drive's trash."""
from __future__ import annotations

import tempfile
from pathlib import Path

from core.integrations.base import (IntegrationError, Service, capabilities, line, limit, read, segment, write)
from core.integrations.services._common import BODY_LIMIT
from core.integrations.services._google import GOOGLE, SCOPE

API = "https://www.googleapis.com/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
_EXPORTS = {"application/vnd.google-apps.document": "text/plain",
            "application/vnd.google-apps.spreadsheet": "text/csv",
            "application/vnd.google-apps.presentation": "text/plain"}
_READABLE = (".txt", ".md", ".csv", ".json", ".pdf", ".docx", ".xlsx")
_FIELDS = "id,name,mimeType,modifiedTime,parents,size,trashed"


def _item(api, file_id: str) -> dict:
    return api.get(f"{API}/files/{segment(file_id)}", params={"fields": _FIELDS})


def files(api, query: str = "", count: int = 10) -> list:
    wanted = "trashed = false"
    if query:
        quoted = query.replace("\\", "\\\\").replace("'", "\\'")
        wanted += f" and (name contains '{quoted}' or fullText contains '{quoted}')"
    params = {"q": wanted, "pageSize": count, "fields": f"files({_FIELDS})"}
    if not query:
        params["orderBy"] = "modifiedTime desc"
    return api.get(f"{API}/files", params=params).get("files", [])


def _describe(item: dict) -> str:
    kind = "folder" if item.get("mimeType") == FOLDER else "file"
    return f"[{item['id']}] {line(item.get('name'), 120)} ({kind}, changed {str(item.get('modifiedTime', ''))[:10]})"


def _search(api, args):
    return "\n".join(map(_describe, files(api, args.get("query", ""), limit(args)))) or "No files found."


def _read(api, args):
    item = _item(api, args["id"])
    kind, name = item.get("mimeType", ""), str(item.get("name", ""))
    address = f"{API}/files/{segment(item['id'])}"
    if kind in _EXPORTS:
        text = api.get(f"{address}/export", params={"mimeType": _EXPORTS[kind]}, raw=True).decode("utf-8", "replace")
    elif Path(name).suffix.lower() in _READABLE:
        from core.documents import extract
        data = api.get(address, params={"alt": "media"}, raw=True)
        with tempfile.TemporaryDirectory() as folder:  # gone as soon as it is read
            path = Path(folder) / f"download{Path(name).suffix.lower()}"
            path.write_bytes(data)
            try:
                text = extract.read(path).text
            except (ValueError, OSError) as error:
                raise IntegrationError(f"The file could not be read: {line(error, 120)}") from None
    else:
        raise IntegrationError(f"{line(name, 80)} is not a kind of file that can be read here.")
    return f"{line(name, 120)}\n\n{text.strip()[:BODY_LIMIT]}"


def _prepare_folder(api, args):
    parent = _item(api, args["folder"]) if args.get("folder") else None
    where = line(parent["name"], 120) if parent else "My Drive"
    return [f"Make the folder “{args['name']}” in {where}"], \
        {"name": args["name"], "parent": parent["id"] if parent else ""}


def _create_folder(api, args):
    body = {"name": args["name"], "mimeType": FOLDER}
    if args["parent"]:
        body["parents"] = [args["parent"]]
    made = api.post(f"{API}/files", json=body, params={"fields": "id"})
    return f"Made the folder [{made['id']}]."


def _prepare_move(api, args):
    item, folder = _item(api, args["id"]), _item(api, args["folder"])
    if folder.get("mimeType") != FOLDER:
        raise IntegrationError("The destination is not a folder.")
    return [f"Move “{line(item['name'], 120)}” into the folder “{line(folder['name'], 120)}”"], \
        {"id": item["id"], "to": folder["id"], "from": ",".join(item.get("parents", []))}


def _move(api, args):
    params = {"addParents": args["to"], "fields": "id"}
    if args["from"]:
        params["removeParents"] = args["from"]
    api.patch(f"{API}/files/{segment(args['id'])}", json={}, params=params)
    return "Moved."


def _prepare_rename(api, args):
    item = _item(api, args["id"])
    return [f"Rename “{line(item['name'], 120)}” to “{args['name']}”"], {"id": item["id"], "name": args["name"]}


def _rename(api, args):
    api.patch(f"{API}/files/{segment(args['id'])}", json={"name": args["name"]})
    return "Renamed."


def _prepare_trash(api, args):
    item = _item(api, args["id"])
    what = "the folder and everything in it" if item.get("mimeType") == FOLDER else "the file"
    return [f"Move {what} “{line(item['name'], 120)}” to Drive's trash"], {"id": item["id"]}


def _trash(api, args):
    api.patch(f"{API}/files/{segment(args['id'])}", json={"trashed": True})
    return "Moved to Drive's trash. It can be restored there."


SERVICE = Service(
    id="google_drive", name="Google Drive", account=GOOGLE,
    read_scopes=(SCOPE + "drive.readonly",), write_scopes=(SCOPE + "drive",),
    check=lambda api: api.get(f"{API}/about", params={"fields": "user(emailAddress)"})["user"]["emailAddress"],
    capabilities=capabilities(
        read("search", "find files by words in their name or text; without words, the newest", _search, "query"),
        read("read", "the text of a document, sheet or file", _read, "id", "id"),
        write("create_folder", "make a folder", _create_folder, _prepare_folder, "name folder", "name"),
        write("move", "move a file into a folder", _move, _prepare_move, "id folder", "id folder"),
        write("rename", "rename a file", _rename, _prepare_rename, "id name", "id name"),
        write("trash", "put a file in the trash", _trash, _prepare_trash, "id", "id"),
    ),
)
