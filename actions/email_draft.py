"""Draft an email and open it in the user's mail program. Nothing is ever sent from here."""
from __future__ import annotations

import re
import webbrowser
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from urllib.parse import quote

from core import file_safety
from core.documents import export
from core.untrusted import Failed

_ADDRESS = re.compile(r"^[^@\s,;<>\"'?&]+@[^@\s,;<>\"'?&]+\.[A-Za-z]{2,}$")
_LINK_LIMIT = 1800  # longer than this and Windows cuts a mailto link


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "draft")
    if action == "read":
        return _read(str(parameters.get("file") or ""))
    to = [a.strip() for a in re.split(r"[;,]", str(parameters.get("to") or "")) if a.strip()]
    wrong = [a for a in to if not _ADDRESS.match(a)]
    if wrong:
        return Failed(f"Not an email address: {wrong[0]}. Ask the user for it; do not guess one.")
    subject = " ".join(str(parameters.get("subject") or "").split())[:200]
    body = str(parameters.get("body") or "").strip()
    if not body:
        return Failed("Say what the message should say.")
    message = EmailMessage()
    message["To"], message["Subject"], message["X-Unsent"] = ", ".join(to), subject, "1"
    message.set_content(body)
    try:
        path = export.new_path(subject or "draft", ".eml")
        path.write_bytes(bytes(message))
    except OSError as error:
        return Failed(f"The draft could not be saved: {error}")
    link = f"mailto:{quote(','.join(to), safe='@,')}?subject={quote(subject)}&body={quote(body)}"
    if len(link) <= _LINK_LIMIT and webbrowser.open(link):
        return f"The draft is open in the mail program, not sent. A copy is saved at {path}."
    return f"The draft is saved at {path}, not sent. Open that file in the mail program to check and send it."


def _read(name: str) -> str:
    from pathlib import Path
    path = Path(name.strip().strip('"')).expanduser()
    if file_safety.is_secret(path):
        return Failed(file_safety.SECRET_REFUSAL)
    if path.suffix.lower() != ".eml" or not path.is_file() or path.stat().st_size > 10_000_000:
        return Failed("Name a saved email file (.eml).")
    message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    part = message.get_body(("plain", "html"))
    text = part.get_content() if part else ""
    if part is not None and part.get_content_type() == "text/html":
        from bs4 import BeautifulSoup
        text = BeautifulSoup(text, "html.parser").get_text("\n")
    head = "\n".join(f"{h}: {message.get(h, '')}" for h in ("From", "To", "Date", "Subject"))
    attached = ", ".join(a.get_filename() or "unnamed" for a in message.iter_attachments())
    return f"{head}\n\n{text[:6000]}" + (f"\n\nAttachments (not opened): {attached}" if attached else "")


TOOL = {
    "name": "email_draft",
    "description": ("Write an email draft and open it in the mail program for the user to check and send, or read a "
                    "saved .eml file. It cannot send and cannot reach a mailbox."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["draft", "read"]},
            "to": {"type": "STRING", "description": "Addresses, only ones the user gave; may be empty"},
            "subject": {"type": "STRING"},
            "body": {"type": "STRING"},
            "file": {"type": "STRING", "description": "For read: the .eml file"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
