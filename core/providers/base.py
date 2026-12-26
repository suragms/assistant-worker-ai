"""The small interface every non-Gemini provider implements.

Gemini Live stays the real-time voice path in main.py. The providers here take
text (typed, or recognised on this PC) and may answer with tool calls, which run
through the same tools and confirmations as Gemini's.
"""
from __future__ import annotations

import ipaddress
import json
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests

from core.app_logging import redact

CONNECT_SECONDS = 10
REPLY_SECONDS = 600  # a long answer from a large model can take minutes
RETRYABLE = ("rate_limit", "server", "network")  # what may well be fine a moment later
_HINTS = {"model": " Check the model name in Settings → AI provider.",
          "rate_limit": " Try again shortly.",
          "quota": " Check the account's credit and limits."}


class ProviderError(Exception):
    """A message that is safe to show the user (never contains a key).

    `kind` is "key", "model", "rate_limit", "quota", "server", "network", "timeout", "request",
    "reply" (an answer that cannot be used) or "setup" (a setting is missing).
    """

    def __init__(self, message: str, kind: str = "reply", retry_after: float | None = None):
        super().__init__(message)
        self.kind, self.retry_after = kind, retry_after

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict | None  # None: the model sent arguments that are not valid JSON


@dataclass
class Reply:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    note: str = ""  # something about this answer the user should know


def to_json_schema(schema):
    """Gemini declarations use "OBJECT"/"STRING"; everyone else wants lower case."""
    if isinstance(schema, list):
        return [to_json_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {key: value.lower() if key == "type" and isinstance(value, str) else to_json_schema(value)
            for key, value in schema.items() if key != "nullable"}


def parameters_of(declaration: dict) -> dict:
    schema = to_json_schema(declaration.get("parameters") or {})
    schema.setdefault("type", "object")
    schema.setdefault("properties", {})
    return schema


def is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def reply_seconds(config: dict) -> float:
    """How long to wait for an answer: the setting ai_timeout_seconds, kept within reason."""
    try:
        seconds = float(config.get("ai_timeout_seconds") or REPLY_SECONDS)
    except (TypeError, ValueError):
        seconds = REPLY_SECONDS
    return min(1800.0, max(10.0, seconds))


def _failure(host: str, response) -> ProviderError:
    """What a refusal of the request means."""
    status = response.status_code
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        error = None
    detail = str((error.get("message") if isinstance(error, dict) else error) or "no details")
    code = f"{error.get('code')} {error.get('type')}" if isinstance(error, dict) else ""
    if status == 402 or "quota" in code or "billing" in code:
        kind = "quota"
    elif status in (401, 403) or (status == 400 and "api key not valid" in detail.lower()):  # Google says 400
        kind = "key"
    else:
        kind = {404: "model", 429: "rate_limit"}.get(status, "server" if status >= 500 else "request")
    if kind == "key":  # a service may quote part of the key back, so its words are left out
        return ProviderError(f"{host} rejected the API key ({status}). Check it in Settings → AI provider.", kind)
    try:
        retry_after = min(3600.0, max(0.0, float(response.headers.get("retry-after"))))
    except (TypeError, ValueError):
        retry_after = None
    detail = redact(detail)[:300].rstrip(". ")
    return ProviderError(f"{host} answered {status}: {detail}.{_HINTS.get(kind, '')}", kind, retry_after)


def _call(method, url: str, headers: dict | None, timeout: float, **body) -> dict:
    """One HTTP call that answers in JSON. Every failure is a ProviderError that says what kind it was."""
    host = urlparse(url).netloc
    try:
        response = method(url, headers=headers or {}, timeout=(CONNECT_SECONDS, timeout),
                          allow_redirects=False, **body)
    except requests.ReadTimeout:
        raise ProviderError(f"{host} did not answer within {timeout:.0f} seconds.", "timeout") from None
    except requests.RequestException as exc:
        raise ProviderError(f"Could not reach {host} ({type(exc).__name__}).", "network") from None
    if response.status_code != 200:
        raise _failure(host, response)
    try:
        return response.json()
    except ValueError:
        raise ProviderError(f"{host} sent a reply that is not JSON.") from None


def stream_json(url: str, body: dict, headers: dict | None = None, timeout: float = 120):
    """The JSON objects of a streamed answer, as server-sent events or one object a line.

    `timeout` is the longest wait between two pieces."""
    host = urlparse(url).netloc
    try:
        response = requests.post(url, headers=headers or {}, json=body, stream=True, allow_redirects=False,
                                 timeout=(CONNECT_SECONDS, timeout))
        with response:
            if response.status_code != 200:
                raise _failure(host, response)
            for raw in response.iter_lines():
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    line = line[5:].strip()
                if not line.startswith("{"):
                    continue  # event names, comments, blank lines and the closing [DONE]
                try:
                    yield json.loads(line)
                except ValueError:
                    raise ProviderError(f"{host} sent a piece of a reply that is not JSON.") from None
    except requests.ReadTimeout:
        raise ProviderError(f"{host} stopped answering for {timeout:.0f} seconds.", "timeout") from None
    except requests.RequestException as exc:
        raise ProviderError(f"Lost the connection to {host} ({type(exc).__name__}).", "network") from None


def post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 120) -> dict:
    return _call(requests.post, url, headers, timeout, json=body)


def get_json(url: str, headers: dict | None = None, timeout: float = 15) -> dict:
    return _call(requests.get, url, headers, timeout)
