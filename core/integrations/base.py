"""What every integration is made of.

An Account holds a sign-in. A Service uses one account and offers capabilities, each marked
read or write. A new service is a file in `services/` that declares a SERVICE; nothing else changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

READ, WRITE, OFF = "read", "write", "off"


class IntegrationError(Exception):
    """A sentence for the user, with a code for the program.

    Codes: setup, not_connected, expired, forbidden, not_found, bad_request, rate_limited,
    unavailable, unknown_outcome (a change that may or may not have happened)."""

    def __init__(self, message: str, code: str = "bad_request"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Account:
    id: str
    name: str
    methods: tuple              # of "oauth", "device", "token"
    hosts: tuple                # the only hosts its token is ever sent to
    setup: str                  # what the user has to do before connecting, in one or two lines
    authorize_url: str = ""
    token_url: str = ""
    device_url: str = ""
    revoke_url: str = ""
    redirect_host: str = "127.0.0.1"
    base_scopes: tuple = ()     # asked for whenever signing in
    auth_extra: tuple = ()      # (name, value) pairs added to the sign-in address
    needs_secret: bool = False
    headers: tuple = ()         # (name, value) pairs sent with every request


@dataclass(frozen=True)
class Capability:
    name: str
    access: str                 # READ or WRITE
    does: str
    run: Callable               # run(api, args) -> str
    params: tuple = ()
    required: tuple = ()
    prepare: Callable | None = None  # prepare(api, args) -> (lines to show, args pinned to what was shown)


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    account: Account
    capabilities: dict          # name -> Capability
    check: Callable             # check(api) -> who is signed in; raises IntegrationError
    read_scopes: tuple = ()
    write_scopes: tuple = ()

    def scopes(self, level: str) -> tuple:
        if level == OFF:
            return ()
        return self.read_scopes + (self.write_scopes if level == WRITE else ())


def failed(error: "IntegrationError"):
    """The tool answer for a failure, keeping its code so that work running steps knows what kind it was."""
    from core.untrusted import Failed
    answer = Failed(str(error))
    answer.code = error.code
    return answer


def read(name: str, does: str, run: Callable, params: str = "", required: str = "") -> Capability:
    return Capability(name, READ, does, run, tuple(params.split()), tuple(required.split()))


def write(name: str, does: str, run: Callable, prepare: Callable, params: str = "", required: str = "") -> Capability:
    return Capability(name, WRITE, does, run, tuple(params.split()), tuple(required.split()), prepare)


def capabilities(*items: Capability) -> dict:
    return {item.name: item for item in items}


def limit(args: dict, default: int = 10, most: int = 25) -> int:
    try:
        return max(1, min(most, int(str(args.get("limit") or default))))
    except ValueError:
        return default


def line(text, size: int = 200) -> str:
    """Text from a service on one line, short enough for a list."""
    return " ".join(str(text or "").split())[:size]


def segment(value: str) -> str:
    """An id as one piece of an address: it cannot reach another path."""
    from urllib.parse import quote
    value = str(value or "").strip()
    if not value or value in (".", ".."):
        raise IntegrationError("That is not a valid id.", "bad_request")
    return quote(value, safe="")
