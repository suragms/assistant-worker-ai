"""Realistic answers for every connector, and one call of every capability."""
import base64

GOOGLE_MESSAGE = {"id": "m1", "threadId": "t1", "snippet": "Are you free?", "labelIds": ["UNREAD", "IMPORTANT"],
                  "payload": {"mimeType": "multipart/alternative", "headers": [
                      {"name": "From", "value": "Dana <dana@example.com>"}, {"name": "Subject", "value": "Interview"},
                      {"name": "To", "value": "me@example.com"}, {"name": "Message-ID", "value": "<a@x.example>"},
                      {"name": "Date", "value": "Mon, 4 Jan 2027 10:00:00 +0000"}],
                      "parts": [{"mimeType": "text/plain", "body": {
                          "data": base64.urlsafe_b64encode(b"Are you free on Tuesday?").decode()}}]}}
GOOGLE_EVENT = {"id": "e1", "summary": "Standup", "start": {"dateTime": "2027-01-04T10:00:00Z"},
                "end": {"dateTime": "2027-01-04T10:30:00Z"}, "attendees": [{"email": "dana@example.com"}]}
DRIVE_FILE = {"id": "f1", "name": "Plan", "mimeType": "application/vnd.google-apps.document",
              "modifiedTime": "2027-01-01T00:00:00Z", "parents": ["root"]}
DRIVE_FOLDER = {"id": "d1", "name": "Projects", "mimeType": "application/vnd.google-apps.folder"}
ISSUE = {"number": 7, "title": "Crash on start", "user": {"login": "octo"}, "updated_at": "2027-01-01T00:00:00Z",
         "repository_url": "https://api.github.com/repos/o/r", "body": "It crashes."}
OUTLOOK_MESSAGE = {"id": "o1", "subject": "Offer", "from": {"emailAddress": {"name": "Sam", "address": "sam@example.com"}},
                   "toRecipients": [], "receivedDateTime": "2027-01-04T09:00:00Z", "bodyPreview": "Hi",
                   "isRead": False, "importance": "high", "body": {"contentType": "text", "content": "Hi there"}}
OUTLOOK_EVENT = {"id": "c1", "subject": "Review", "start": {"dateTime": "2027-01-04T10:00:00.0000000"},
                 "end": {"dateTime": "2027-01-04T11:00:00.0000000"}, "attendees": [], "showAs": "busy"}
PAGE = {"object": "page", "id": "p1", "last_edited_time": "2027-01-01T00:00:00Z",
        "properties": {"Name": {"type": "title", "title": [{"plain_text": "Roadmap"}]}}}


def stand_in(fake):
    on = fake.on
    on("GET", "/users/me/messages", {"messages": [{"id": "m1"}]})
    on("GET", "/messages/m1", GOOGLE_MESSAGE)
    on("POST", "/messages/send", {"id": "s1"})
    on("POST", "/drafts", {"id": "r1"})
    on("GET", "/calendars/primary/events", {"items": [GOOGLE_EVENT]})
    on("POST", "/calendars/primary/events", {"id": "e2"})
    on("GET", "/events/e1", GOOGLE_EVENT)
    on("PATCH", "/events/e1", GOOGLE_EVENT)
    on("DELETE", "/events/e1", None)
    on("GET", "/drive/v3/files", {"files": [DRIVE_FILE]})
    on("GET", "/files/f1", DRIVE_FILE)
    on("GET", "/files/d1", DRIVE_FOLDER)
    on("GET", "/files/f1/export", b"The plan.")
    on("POST", "/drive/v3/files", {"id": "d2"})
    on("PATCH", "/files/f1", {"id": "f1"})
    on("GET", "/user/repos", [{"full_name": "o/r", "pushed_at": "2027-01-01", "open_issues_count": 1}])
    on("GET", "/search/issues", {"items": [ISSUE]})
    on("GET", "/repos/o/r/issues", [ISSUE])
    on("GET", "/repos/o/r/pulls", [{**ISSUE, "number": 8, "head": {}}])
    on("GET", "/repos/o/r/commits", [{"sha": "abcdef0123", "commit": {"message": "Fix\n\nmore",
                                                                     "author": {"date": "2027-01-01T00:00:00Z"}}}])
    on("GET", "/issues/7", ISSUE)
    on("GET", "/issues/7/comments", [{"user": {"login": "dana"}, "body": "Same here"}])
    on("POST", "/repos/o/r/issues", {"number": 9})
    on("POST", "/issues/7/comments", {"id": 1})
    on("GET", "/conversations.list", {"ok": True, "channels": [{"id": "C1", "name": "general"}]})
    on("GET", "/conversations.history", {"ok": True, "messages": [{"ts": "1800000000.0", "user": "U1", "text": "Ship?"}]})
    on("GET", "/users.info", {"ok": True, "user": {"real_name": "Dana"}})
    on("GET", "/search.messages", {"ok": True, "messages": {"matches": [
        {"ts": "1800000000.0", "username": "dana", "channel": {"name": "general"}, "text": "Ship it"}]}})
    on("POST", "/chat.postMessage", {"ok": True})
    on("GET", "/mailFolders/inbox/messages", {"value": [OUTLOOK_MESSAGE]})
    on("GET", "/v1.0/me/messages", {"value": [OUTLOOK_MESSAGE]})
    on("GET", "/me/messages/o1", OUTLOOK_MESSAGE)
    on("POST", "/me/sendMail", None)
    on("POST", "/v1.0/me/messages", {"id": "o2"})
    on("POST", "/me/messages/o1/reply", None)
    on("GET", "/me/calendarView", {"value": [OUTLOOK_EVENT]})
    on("POST", "/me/events", {"id": "c2"})
    on("GET", "/me/events/c1", OUTLOOK_EVENT)
    on("PATCH", "/me/events/c1", OUTLOOK_EVENT)
    on("DELETE", "/me/events/c1", None)
    on("POST", "/v1/search", {"results": [PAGE]})
    on("GET", "/pages/p1", PAGE)
    on("GET", "/blocks/p1/children", {"results": [
        {"type": "paragraph", "paragraph": {"rich_text": [{"plain_text": "Ship in March"}]}}], "has_more": False})
    on("POST", "/v1/pages", {"id": "p2"})
    on("PATCH", "/blocks/p1/children", {"results": []})
    return fake


_DATES = {"start": "2027-01-04", "end": "2027-01-06"}
_NEW = {"title": "Plan review", "start": "2027-01-05 14:00", "location": "Room 1", "body": "Agenda",
        "attendees": "dana@example.com"}
_MAIL = {"to": "dana@example.com", "cc": "sam@example.com", "subject": "Hi", "body": "Hello"}

# "service.operation": (values, something the answer says)
CALLS = {
    "gmail.search": ({"query": "is:unread"}, "Interview"),
    "gmail.read": ({"id": "m1"}, "Are you free on Tuesday?"),
    "gmail.draft": (_MAIL, "not been sent"),
    "gmail.send": (_MAIL, "Sent."),
    "gmail.reply": ({"id": "m1", "body": "Yes"}, "Sent."),
    "google_calendar.list": (_DATES, "Standup"),
    "google_calendar.free": (_DATES, "Mon 04 Jan"),
    "google_calendar.create": (_NEW, "e2"),
    "google_calendar.update": ({"id": "e1", "start": "2027-01-05 09:00"}, "Changed"),
    "google_calendar.delete": ({"id": "e1"}, "Deleted"),
    "google_drive.search": ({"query": "plan's"}, "Plan"),
    "google_drive.read": ({"id": "f1"}, "The plan."),
    "google_drive.create_folder": ({"name": "Archive", "folder": "d1"}, "d2"),
    "google_drive.move": ({"id": "f1", "folder": "d1"}, "Moved."),
    "google_drive.rename": ({"id": "f1", "name": "Plan 2027"}, "Renamed."),
    "google_drive.trash": ({"id": "f1"}, "trash"),
    "github.repositories": ({}, "o/r"),
    "github.issues": ({"repo": "o/r"}, "Crash on start"),
    "github.pulls": ({"repo": "o/r"}, "o/r#8 PR"),
    "github.activity": ({}, "abcdef0 2027-01-01 Fix"),
    "github.read": ({"repo": "o/r", "number": "#7"}, "Same here"),
    "github.create_issue": ({"repo": "o/r", "title": "Bug", "body": "Details"}, "o/r#9"),
    "github.comment": ({"repo": "o/r", "number": "7", "body": "Fixed"}, "Commented."),
    "slack.channels": ({}, "#general"),
    "slack.history": ({"channel": "#general"}, "Dana: Ship?"),
    "slack.search": ({"query": "ship"}, "Ship it"),
    "slack.post": ({"channel": "general", "body": "<!channel> done"}, "Posted."),
    "outlook_mail.search": ({}, "Offer"),
    "outlook_mail.read": ({"id": "o1"}, "Hi there"),
    "outlook_mail.draft": (_MAIL, "not been sent"),
    "outlook_mail.send": (_MAIL, "Sent."),
    "outlook_mail.reply": ({"id": "o1", "body": "Thanks"}, "Sent."),
    "outlook_calendar.list": (_DATES, "Review"),
    "outlook_calendar.free": (_DATES, "Mon 04 Jan"),
    "outlook_calendar.create": (_NEW, "c2"),
    "outlook_calendar.update": ({"id": "c1", "title": "Design review"}, "Changed"),
    "outlook_calendar.delete": ({"id": "c1"}, "Deleted"),
    "notion.search": ({"query": "road"}, "Roadmap"),
    "notion.read": ({"id": "p1"}, "Ship in March"),
    "notion.create_page": ({"parent": "p1", "title": "Notes", "body": "Line one\nLine two"}, "p2"),
    "notion.append": ({"id": "p1", "body": "More"}, "Added"),
}
