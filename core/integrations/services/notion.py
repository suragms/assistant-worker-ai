"""Notion: search pages shared with the integration, read them, add pages and text."""
from __future__ import annotations

from core.integrations.base import Account, IntegrationError, Service, capabilities, line, limit, read, segment, write
from core.integrations.services._common import BODY_LIMIT

API = "https://api.notion.com/v1"
NOTION = Account(
    id="notion", name="Notion", methods=("token",), hosts=("api.notion.com",),
    setup=("Make an internal integration at notion.so/my-integrations, share the pages it may see with it, and "
           "paste its Internal Integration Secret."),
    headers=(("Notion-Version", "2022-06-28"),),
)


def _plain(rich: list) -> str:
    return "".join(str(part.get("plain_text", "")) for part in rich or [])


def _title(item: dict) -> str:
    if item.get("title"):  # a database
        return _plain(item["title"])
    for prop in (item.get("properties") or {}).values():
        if prop.get("type") == "title":
            return _plain(prop.get("title"))
    return "(untitled)"


def pages(api, query: str = "", count: int = 10) -> list:
    body = {"page_size": count, "sort": {"direction": "descending", "timestamp": "last_edited_time"}}
    if query:
        body["query"] = query
    return api.post(f"{API}/search", json=body, safe=True).get("results", [])


def _search(api, args):
    return "\n".join(f"[{p['id']}] {line(_title(p), 120)} ({p.get('object', 'page')}, edited "
                     f"{str(p.get('last_edited_time', ''))[:10]})"
                     for p in pages(api, args.get("query", ""), limit(args))) or "Nothing found."


def _read(api, args):
    page = segment(args["id"])
    title = _title(api.get(f"{API}/pages/{page}"))
    lines, cursor = [title, ""], None
    for _ in range(3):  # up to 300 blocks
        params = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        reply = api.get(f"{API}/blocks/{page}/children", params=params)
        for block in reply.get("results", []):
            content = block.get(block.get("type", ""), {})
            if isinstance(content, dict):
                text = _plain(content.get("rich_text"))
                if block.get("type") == "to_do":
                    text = f"[{'x' if content.get('checked') else ' '}] {text}"
                if text:
                    lines.append(text)
        cursor = reply.get("next_cursor")
        if not reply.get("has_more"):
            break
    return "\n".join(lines)[:BODY_LIMIT]


def _blocks(text: str) -> list:
    pieces = [p for paragraph in text.split("\n") for p in
              ([paragraph[i:i + 2000] for i in range(0, len(paragraph), 2000)] or [""])]
    return [{"object": "block", "type": "paragraph",
             "paragraph": {"rich_text": [{"type": "text", "text": {"content": p}}] if p else []}}
            for p in pieces]


def _whole(text: str) -> str:
    """Notion takes 100 blocks at once. Longer text is refused, never sent cut short."""
    if len(_blocks(text)) > 100:
        raise IntegrationError("That is too long for one Notion change. Send it in parts.")
    return text


def _prepare_create(api, args):
    parent = api.get(f"{API}/pages/{segment(args['parent'])}")
    body = _whole(args.get("body", ""))
    return [f"Make the Notion page “{args['title']}” under “{line(_title(parent), 120)}”", "", body], \
        {"parent": parent["id"], "title": args["title"], "body": body}


def _create(api, args):
    made = api.post(f"{API}/pages", json={
        "parent": {"page_id": args["parent"]},
        "properties": {"title": {"title": [{"type": "text", "text": {"content": args["title"][:2000]}}]}},
        "children": _blocks(args["body"]) if args["body"] else []})
    return f"Made the page [{made['id']}]."


def _prepare_append(api, args):
    _whole(args["body"])
    page = api.get(f"{API}/pages/{segment(args['id'])}")
    return [f"Add to the Notion page “{line(_title(page), 120)}”", "", args["body"]], \
        {"id": page["id"], "body": args["body"]}


def _append(api, args):
    api.patch(f"{API}/blocks/{segment(args['id'])}/children", json={"children": _blocks(args["body"])})
    return "Added to the page."


SERVICE = Service(
    id="notion", name="Notion", account=NOTION,
    check=lambda api: api.get(f"{API}/users/me").get("name") or "the integration",
    capabilities=capabilities(
        read("search", "find pages and databases by title", _search, "query"),
        read("read", "the text of a page", _read, "id", "id"),
        write("create_page", "make a page under another", _create, _prepare_create, "parent title body",
              "parent title"),
        write("append", "add text to the end of a page", _append, _prepare_append, "id body", "id body"),
    ),
)
