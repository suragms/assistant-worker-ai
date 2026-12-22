"""The small interface every non-Gemini provider implements.

Gemini Live stays the real-time voice path in main.py. The providers here take
text (typed, or recognised on this PC) and may answer with tool calls, which run
through the same tools and confirmations as Gemini's.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests


class ProviderError(Exception):
    """A message that is safe to show the user (never contains a key)."""


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict | None  # None: the model sent arguments that are not valid JSON


@dataclass
class Reply:
    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)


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


def post_json(url: str, body: dict, headers: dict | None = None, timeout: float = 120) -> dict:
    try:
        response = requests.post(url, json=body, headers=headers or {}, timeout=timeout,
                                 allow_redirects=False)
    except requests.RequestException as exc:
        raise ProviderError(f"Could not reach {urlparse(url).netloc} ({type(exc).__name__}).") from None
    if response.status_code != 200:
        try:
            error = response.json().get("error")
            detail = error.get("message") if isinstance(error, dict) else error
        except (ValueError, AttributeError):
            detail = None
        raise ProviderError(f"{urlparse(url).netloc} answered {response.status_code}: "
                            f"{str(detail or 'no details')[:300]}")
    try:
        return response.json()
    except ValueError:
        raise ProviderError(f"{urlparse(url).netloc} sent a reply that is not JSON.") from None
