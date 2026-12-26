"""Outlook mail through Microsoft Graph."""
from __future__ import annotations

from core.integrations.base import IntegrationError, Service, capabilities, line, limit, read, segment, write
from core.integrations.services._common import BODY_LIMIT, addresses
from core.integrations.services._microsoft import GRAPH, MICROSOFT

_SELECT = "id,subject,from,toRecipients,receivedDateTime,bodyPreview,isRead,importance,conversationId,flag"
_TEXT = {"Prefer": 'outlook.body-content-type="text"'}


def _who(entry: dict) -> str:
    found = (entry or {}).get("emailAddress", {})
    return f"{found.get('name', '')} <{found.get('address', '')}>".strip()


def _record(item: dict) -> dict:
    return {"id": item["id"], "thread": item.get("conversationId", ""), "from": _who(item.get("from")),
            "to": ", ".join(_who(r) for r in item.get("toRecipients", [])),
            "subject": item.get("subject") or "(no subject)", "date": str(item.get("receivedDateTime", ""))[:16],
            "preview": line(item.get("bodyPreview"), 200), "unread": not item.get("isRead", True), "bulk": False,
            "flagged": item.get("importance") == "high" or (item.get("flag") or {}).get("flagStatus") == "flagged"}


def messages(api, query: str = "", count: int = 10) -> list:
    params = {"$top": count, "$select": _SELECT}
    if query:
        params["$search"] = '"{}"'.format(query.replace("\\", " ").replace('"', " "))
        address = f"{GRAPH}/me/messages"
    else:
        params["$orderby"] = "receivedDateTime desc"
        address = f"{GRAPH}/me/mailFolders/inbox/messages"
    return [_record(i) for i in api.get(address, params=params).get("value", [])]


def _search(api, args):
    found = messages(api, args.get("query", ""), limit(args))
    return "\n".join(f"[{m['id']}] {m['date'].replace('T', ' ')} {line(m['from'], 60)}: {line(m['subject'], 100)}"
                     f"{' (unread)' if m['unread'] else ''}\n    {m['preview']}" for m in found) or "No messages found."


def _get(api, message_id: str) -> dict:
    return api.get(f"{GRAPH}/me/messages/{segment(message_id)}", headers=_TEXT)


def _read(api, args):
    item = _get(api, args["id"])
    record = _record(item)
    body = str((item.get("body") or {}).get("content", "")).strip()
    return (f"From: {record['from']}\nTo: {record['to']}\nSubject: {record['subject']}\n"
            f"Date: {record['date']}\n\n{body[:BODY_LIMIT]}")


def _recipients(found: list) -> list:
    return [{"emailAddress": {"address": a}} for a in found]


def _prepare_new(api, args):
    to, cc = addresses(args["to"]), addresses(args.get("cc", ""))
    subject, body = " ".join(args.get("subject", "").split()), args["body"]
    lines = [f"To: {', '.join(to)}", *([f"Cc: {', '.join(cc)}"] if cc else []), f"Subject: {subject}", "", body]
    message = {"subject": subject, "body": {"contentType": "Text", "content": body},
               "toRecipients": _recipients(to), "ccRecipients": _recipients(cc)}
    return lines, {"message": message}


def _send(api, args):
    api.post(f"{GRAPH}/me/sendMail", json={"message": args["message"], "saveToSentItems": True})
    return "Sent."


def _draft(api, args):
    api.post(f"{GRAPH}/me/messages", json=args["message"])
    return "Saved in Outlook's drafts. It has not been sent."


def _prepare_reply(api, args):
    item = _get(api, args["id"])
    reply_to = item.get("replyTo") or [item.get("from") or {}]
    to = addresses(", ".join(r.get("emailAddress", {}).get("address", "") for r in reply_to))
    if not to:
        raise IntegrationError("The message has no sender to answer.")
    subject = str(item.get("subject") or "")
    lines = [f"To: {', '.join(to)}", f"Subject: Re: {line(subject)}", "", args["body"]]
    return lines, {"id": item["id"], "body": args["body"], "to": to}


def _reply(api, args):
    api.post(f"{GRAPH}/me/messages/{segment(args['id'])}/reply",
             json={"message": {"toRecipients": _recipients(args["to"])}, "comment": args["body"]})
    return "Sent."


SERVICE = Service(
    id="outlook_mail", name="Outlook Mail", account=MICROSOFT,
    read_scopes=("Mail.Read",), write_scopes=("Mail.ReadWrite", "Mail.Send"),
    check=lambda api: api.get(f"{GRAPH}/me")["userPrincipalName"],
    capabilities=capabilities(
        read("search", "find mail; without words, the newest in the inbox", _search, "query"),
        read("read", "one whole message", _read, "id", "id"),
        write("draft", "save a draft in Outlook", _draft, _prepare_new, "to cc subject body", "to body"),
        write("send", "send a new message", _send, _prepare_new, "to cc subject body", "to subject body"),
        write("reply", "answer a message", _reply, _prepare_reply, "id body", "id body"),
    ),
)
