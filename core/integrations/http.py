"""The one way an integration reaches the network.

HTTPS only, only to the hosts named, no redirects followed. A read is tried again when the
service is busy or unreachable; a change never is, because it may already have happened.
"""
from __future__ import annotations

import json as jsonlib
import time
from urllib.parse import urlsplit

import requests

from core.app_logging import redact
from core.integrations.base import IntegrationError, line

TIMEOUT = (10, 30)
TRIES = 3
LONGEST_WAIT = 30
MAX_BYTES = 10 * 1024 * 1024
_sleep = time.sleep


def _message(response) -> str:
    """What the service said went wrong, short and without keys."""
    try:
        data = response.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    found = error.get("message") if isinstance(error, dict) else data.get("error_description") or error \
        or data.get("message")
    return line(redact(str(found or "")), 160)


def _problem(response, service: str) -> IntegrationError:
    status, said = response.status_code, _message(response)
    tail = f" ({said})" if said else ""
    if status == 401:
        return IntegrationError(f"{service} no longer accepts the sign-in. Connect it again.", "expired")
    if status == 429 or status == 403 and response.headers.get("x-ratelimit-remaining") == "0":
        return IntegrationError(f"{service} asks to slow down. Try again in a few minutes.", "rate_limited")
    if status == 403:
        return IntegrationError(f"{service} does not allow that with the permissions given{tail}.", "forbidden")
    if status == 404:
        return IntegrationError(f"{service} could not find that{tail}.", "not_found")
    if status >= 500:
        return IntegrationError(f"{service} is having trouble ({status}). Try again later.", "unavailable")
    return IntegrationError(f"{service} did not accept the request ({status}){tail}.", "bad_request")


def _wait_for(response, attempt: int) -> float:
    try:
        return float(response.headers.get("retry-after"))
    except (TypeError, ValueError):
        return 1.0 * (attempt + 1) ** 2


def request(method: str, url: str, *, hosts: tuple, service: str, headers: dict | None = None,
            params: dict | None = None, json=None, data=None, raw: bool = False, safe: bool = False):
    """The parsed JSON answer (or the bytes, with `raw`). IntegrationError for everything else."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in hosts or parts.username or parts.port not in (None, 443):
        raise IntegrationError(f"{service} may not be asked at that address.", "forbidden")
    method = method.upper()
    reading = method == "GET" or safe  # `safe`: a search that the service takes as a POST
    for attempt in range(TRIES if reading else 1):
        last = attempt == (TRIES if reading else 1) - 1
        try:
            with requests.request(method, url, headers=headers, params=params, json=json, data=data,
                                  timeout=TIMEOUT, allow_redirects=False, stream=True) as response:
                if response.status_code >= 300:
                    if reading and not last and response.status_code in (429, 500, 502, 503, 504):
                        wait = _wait_for(response, attempt)
                        if wait <= LONGEST_WAIT:
                            _sleep(wait)
                            continue
                    if not reading and response.status_code >= 500:
                        raise IntegrationError(
                            f"{service} failed while making the change, so it may or may not have happened. "
                            "Check before trying again.", "unknown_outcome")
                    raise _problem(response, service)
                body = bytearray()
                for chunk in response.iter_content(65536):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise IntegrationError(f"{service} sent more than can be taken in.", "bad_request")
                if raw:
                    return bytes(body)
                if not body:
                    return {}
                try:
                    return jsonlib.loads(body.decode("utf-8"))
                except ValueError:
                    raise IntegrationError(f"{service} sent an answer that could not be read.",
                                           "unavailable") from None
        except requests.ConnectTimeout:
            if not last:
                _sleep(1.0 * (attempt + 1))
                continue
            raise IntegrationError(f"{service} could not be reached.", "unavailable") from None
        except requests.RequestException:
            if reading and not last:
                _sleep(1.0 * (attempt + 1))
                continue
            if reading:
                raise IntegrationError(f"{service} could not be reached.", "unavailable") from None
            raise IntegrationError(f"The connection to {service} broke, so the change may or may not have happened. "
                                   "Check before trying again.", "unknown_outcome") from None
