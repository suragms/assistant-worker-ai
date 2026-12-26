"""Gmail: search, read, summarize what is read, draft, send and reply."""
from __future__ import annotations

import base64
import re
from email.message import EmailMessage
from email.utils import parseaddr

from core.integrations.base import Service, capabilities, line, limit, read, segment, write
from core.integrations.services._common import BODY_LIMIT, addresses
from core.integrations.services._google import GOOGLE, SCOPE

API = "https://gmail.googleapis.com/gmail/v1/users/me"
_HEADERS = ("From", "To", "Cc", "Subject", "Date", "Message-ID", "References", "Reply-To", "List-Unsubscribe")


def _headers(message: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in message.get("payload", {}).get("headers", [])}


def _get(api, message_id: str, full: bool = False) -> dict:
    params = [("format", "full")] if full else [("format", "metadata")] + [("metadataHeaders", h) for h in _HEADERS]
    return api.get(f"{API}/messages/{segment(message_id)}", params=params)


def _plain(part: dict, wanted: str = "text/plain") -> str:
    if part.get("mimeType") == wanted and part.get("body", {}).get("data"):
        data = part["body"]["data"]
        return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")
    for child in part.get("parts", []):
        found = _plain(child, wanted)
        if found:
            return found
    return ""


def _text(message: dict) -> str:
    payload = message.get("payload", {})
    found = _plain(payload)
    if not found:
        found = re.sub(r"<(style|script)\b.*?</\1>|<[^>]+>", " ", _plain(payload, "text/html"), flags=re.S | re.I)
    return re.sub(r"\n{3,}", "\n\n", found).strip()


def messages(api, query: str = "", count: int = 10) -> list:
    """The newest matching messages as plain records, for the productivity features too."""
    params = {"maxResults": count}
    if query:
        params["q"] = query
    out = []
    for item in api.get(f"{API}/messages", params=params).get("messages", [])[:count]:
        message = _get(api, item["id"])
        head = _headers(message)
        out.append({"id": message["id"], "thread": message.get("threadId", ""), "from": head.get("from", ""),
                    "to": head.get("to", ""), "subject": head.get("subject", "(no subject)"),
                    "date": head.get("date", ""), "preview": line(message.get("snippet"), 200),
                    "unread": "UNREAD" in message.get("labelIds", []),
                    "bulk": "list-unsubscribe" in head,
                    "flagged": bool({"IMPORTANT", "STARRED"} & set(message.get("labelIds", [])))})
    return out


def _search(api, args):
    found = messages(api, args.get("query", ""), limit(args))
    return "\n".join(f"[{m['id']}] {line(m['date'], 31)} {line(m['from'], 60)}: {line(m['subject'], 100)}"
                     f"{' (unread)' if m['unread'] else ''}\n    {m['preview']}" for m in found) or "No messages found."


def _read(api, args):
    message = _get(api, args["id"], full=True)
    head = _headers(message)
    shown = "\n".join(f"{name}: {head[name.lower()]}" for name in ("From", "To", "Cc", "Subject", "Date")
                      if head.get(name.lower()))
    return f"{shown}\n\n{_text(message)[:BODY_LIMIT]}"


def _raw(to: list, cc: list, subject: str, body: str, reply_to: str = "", references: str = "") -> str:
    message = EmailMessage()
    message["To"], message["Subject"] = ", ".join(to), " ".join(subject.split())
    if cc:
        message["Cc"] = ", ".join(cc)
    if reply_to:
        message["In-Reply-To"] = reply_to
        message["References"] = f"{references} {reply_to}".strip()
    message.set_content(body)
    return base64.urlsafe_b64encode(bytes(message)).decode("ascii")


def _lines(to: list, cc: list, subject: str, body: str) -> list:
    return [f"To: {', '.join(to)}", *([f"Cc: {', '.join(cc)}"] if cc else []), f"Subject: {subject}", "", body]


def _prepare_new(api, args):
    to, cc = addresses(args["to"]), addresses(args.get("cc", ""))
    subject, body = " ".join(args.get("subject", "").split()), args["body"]
    return _lines(to, cc, subject, body), {"raw": _raw(to, cc, subject, body)}


def _prepare_reply(api, args):
    original = _get(api, args["id"])
    head = _headers(original)
    to = addresses(parseaddr(head.get("reply-to") or head.get("from", ""))[1])
    subject = head.get("subject", "")
    subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    raw = _raw(to, [], subject, args["body"], head.get("message-id", ""), head.get("references", ""))
    return _lines(to, [], " ".join(subject.split()), args["body"]), {"raw": raw, "thread": original.get("threadId", "")}


def _send(api, args):
    payload = {"raw": args["raw"]}
    if args.get("thread"):
        payload["threadId"] = args["thread"]
    api.post(f"{API}/messages/send", json=payload)
    return "Sent."


def _draft(api, args):
    api.post(f"{API}/drafts", json={"message": {"raw": args["raw"]}})
    return "Saved in Gmail's drafts. It has not been sent."


SERVICE = Service(
    id="gmail", name="Gmail", account=GOOGLE,
    read_scopes=(SCOPE + "gmail.readonly",), write_scopes=(SCOPE + "gmail.compose",),
    check=lambda api: api.get(f"{API}/profile")["emailAddress"],
    capabilities=capabilities(
        read("search", "find mail; query uses Gmail search such as is:unread newer_than:2d", _search, "query"),
        read("read", "one whole message", _read, "id", "id"),
        write("draft", "save a draft in Gmail", _draft, _prepare_new, "to cc subject body", "to body"),
        write("send", "send a new message", _send, _prepare_new, "to cc subject body", "to subject body"),
        write("reply", "answer a message", _send, _prepare_reply, "id body", "id body"),
    ),
)
