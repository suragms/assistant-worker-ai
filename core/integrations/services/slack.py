"""Slack: search, read channels and post. A draft is written in the conversation; posting asks."""
from __future__ import annotations

import re
from datetime import datetime

from core.integrations.base import (Account, IntegrationError, Service, capabilities, line, limit, read, write)

API = "https://slack.com/api"
SLACK = Account(
    id="slack", name="Slack", methods=("token",), hosts=("slack.com",),
    setup=("Make a Slack app at api.slack.com/apps, add the user token scopes listed in the setup guide, install it "
           "to your workspace and paste the User OAuth Token."),
)
_ENDED = {"invalid_auth", "not_authed", "token_revoked", "token_expired", "account_inactive"}


def _checked(reply: dict) -> dict:
    """Slack answers 200 even when it refuses, so the refusal is read from the answer."""
    if reply.get("ok"):
        return reply
    error = str(reply.get("error", "unknown"))
    if error in _ENDED:
        raise IntegrationError("Slack no longer accepts the token. Connect it again.", "expired")
    if error == "missing_scope":
        raise IntegrationError(f"The Slack app lacks the scope {line(reply.get('needed'), 60)}.", "forbidden")
    if error == "ratelimited":
        raise IntegrationError("Slack asks to slow down. Try again in a minute.", "rate_limited")
    raise IntegrationError(f"Slack refused: {line(error, 60)}.")


def _get(api, method: str, **params) -> dict:
    return _checked(api.get(f"{API}/{method}", params=params))


def _channels(api) -> list:
    return _get(api, "conversations.list", types="public_channel,private_channel", exclude_archived="true",
                limit=200).get("channels", [])


def _channel(api, wanted: str) -> dict:
    wanted = wanted.strip().lstrip("#").lower()
    found = [c for c in _channels(api) if c["id"].lower() == wanted or c.get("name", "").lower() == wanted]
    if len(found) != 1:
        raise IntegrationError(f"There is no channel called {line(wanted, 60)} that you can see.", "not_found")
    return found[0]


def _clock(stamp) -> str:
    try:
        return f"{datetime.fromtimestamp(float(stamp)):%d %b %H:%M}"
    except (TypeError, ValueError, OSError, OverflowError):
        return ""


def _list(api, args):
    return "\n".join(f"#{c['name']}" + (f": {line((c.get('purpose') or {}).get('value'), 80)}"
                                         if (c.get("purpose") or {}).get("value") else "")
                     for c in _channels(api)) or "No channels."


def _name(api, user: str, known: dict) -> str:
    if user not in known:
        try:
            known[user] = _get(api, "users.info", user=user)["user"].get("real_name") or user
        except IntegrationError:
            known[user] = user
    return known[user]


def _history(api, args):
    channel = _channel(api, args["channel"])
    found = _get(api, "conversations.history", channel=channel["id"], limit=limit(args, 20, 50)).get("messages", [])
    known: dict = {}
    lines = [f"{_clock(m.get('ts'))} {_name(api, m.get('user', '?'), known)}: {line(m.get('text'), 500)}"
             for m in reversed(found)]
    return f"#{channel['name']}\n" + ("\n".join(lines) or "No messages.")


def _search(api, args):
    found = _get(api, "search.messages", query=args["query"], count=limit(args)).get("messages", {})
    return "\n".join(f"{_clock(m.get('ts'))} #{m.get('channel', {}).get('name', '?')} {m.get('username', '?')}: "
                     f"{line(m.get('text'), 300)}" for m in found.get("matches", [])) or "Nothing found."


def _prepare_post(api, args):
    channel = _channel(api, args["channel"])
    # Mentions that would ping a whole channel are written out, so they ping nobody.
    text = re.sub(r"<!(channel|here|everyone)[^>]*>", r"@\1", args["body"])
    return [f"Post to #{channel['name']}", "", text], {"channel": channel["id"], "text": text}


def _post(api, args):
    _checked(api.post(f"{API}/chat.postMessage", json={"channel": args["channel"], "text": args["text"]},
                      headers={"Content-Type": "application/json; charset=utf-8"}))
    return "Posted."


SERVICE = Service(
    id="slack", name="Slack", account=SLACK,
    read_scopes=("channels:read", "groups:read", "channels:history", "groups:history", "search:read", "users:read"),
    write_scopes=("chat:write",),
    check=lambda api: "{user} in {team}".format(**_get(api, "auth.test")),
    capabilities=capabilities(
        read("channels", "the channels you can see", _list),
        read("history", "recent messages of a channel, to summarize", _history, "channel", "channel"),
        read("search", "search messages", _search, "query", "query"),
        write("post", "post a message to a channel", _post, _prepare_post, "channel body", "channel body"),
    ),
)
