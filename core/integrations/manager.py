"""Which services exist, which are connected and how far, and the only way to use them.

Every call is checked here: connected, allowed to that level, and the needed values given.
A change is made in two steps, so that what the user approves is exactly what is done.
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from core import notifications
from core.integrations import audit, http, oauth, vault
from core.integrations.base import OFF, READ, WRITE, IntegrationError, Service

logger = logging.getLogger("assistant.integrations")

LEVELS = (OFF, READ, WRITE)
_GRAPH = "https://graph.microsoft.com/"
_services: dict | None = None
_lock = threading.RLock()


def services() -> dict:
    global _services
    with _lock:
        if _services is None:
            from core.integrations import services as package
            found = {}
            for module in pkgutil.iter_modules(package.__path__):
                if module.name.startswith("_"):
                    continue
                try:
                    service = importlib.import_module(f"{package.__name__}.{module.name}").SERVICE
                    found[service.id] = service
                except Exception:  # one broken connector must not take the others away
                    logger.exception("The %s connector could not be loaded", module.name)
            _services = dict(sorted(found.items()))
        return _services


def accounts() -> dict:
    return {service.account.id: service.account for service in services().values()}


def of_account(account_id: str) -> list:
    return [service for service in services().values() if service.account.id == account_id]


def _service(service_id: str) -> Service:
    found = services().get(str(service_id or "").strip().lower())
    if found is None:
        raise IntegrationError("Services: " + ", ".join(services()) + ".", "bad_request")
    return found


def connected(account_id: str) -> bool:
    return bool(vault.load(account_id).get("access_token"))


def level(service_id: str) -> str:
    entry = vault.load(_service(service_id).account.id)
    if not entry.get("access_token"):
        return OFF
    found = entry.get("levels", {}).get(service_id, OFF)
    return found if found in LEVELS else OFF


def status(account_id: str) -> dict:
    """What the dashboard shows. No secrets."""
    entry = vault.load(account_id)
    if not entry:
        state = "not connected"
    elif not entry.get("access_token"):
        state = "needs attention"
        entry["problem"] = entry.get("problem") or "The stored sign-in cannot be read. Connect again."
    else:
        state = "needs attention" if entry.get("problem") else "connected"
    return {"state": state, "identity": entry.get("identity", ""), "problem": entry.get("problem", ""),
            "checked": entry.get("checked", ""), "method": entry.get("method", ""),
            "levels": {s.id: entry.get("levels", {}).get(s.id, OFF) for s in of_account(account_id)}}


# ── calling a service ────────────────────────────────────────────────────────

class Api:
    """A service's way to its own hosts, with the account's sign-in added."""

    _refreshing: dict = {}

    def __init__(self, service: Service):
        self.name, self.account = service.name, service.account

    def get(self, url, params=None, headers=None, raw=False):
        return self._call("GET", url, params=params, headers=headers, raw=raw)

    def post(self, url, json=None, data=None, params=None, headers=None, raw=False, safe=False):
        return self._call("POST", url, json=json, data=data, params=params, headers=headers, raw=raw, safe=safe)

    def patch(self, url, json=None, params=None, headers=None):
        return self._call("PATCH", url, json=json, params=params, headers=headers)

    def delete(self, url, params=None):
        return self._call("DELETE", url, params=params)

    def _token(self, stale: str = "") -> str:
        """The current access token, renewed when it is about to run out or was refused (`stale`)."""
        account = self.account
        with _lock:
            lock = self._refreshing.setdefault(account.id, threading.Lock())
        with lock:
            entry = vault.load(account.id)
            token = entry.get("access_token", "")
            if not token:
                raise IntegrationError(f"{account.name} is not connected.", "not_connected")
            expiring = entry.get("expires_at") and time.time() > float(entry["expires_at"]) - 60
            if not (expiring or stale and token == stale):
                return token
            if not entry.get("refresh_token"):
                if stale:
                    raise IntegrationError(f"The {account.name} sign-in has ended. Connect it again.", "expired")
                return token
            fresh = oauth.refresh(account, entry.get("client_id", ""), entry.get("client_secret", ""),
                                  entry["refresh_token"])
            fresh.pop("granted", None)
            vault.update(account.id, **fresh)
            return fresh["access_token"]

    def _call(self, method, url, headers=None, **options):
        def once(token):
            return http.request(method, url, hosts=self.account.hosts, service=self.name,
                                headers={**dict(self.account.headers), **(headers or {}),
                                         "Authorization": f"Bearer {token}"}, **options)
        token = self._token()
        try:
            return once(token)
        except IntegrationError as error:
            if error.code != "expired":
                raise
            return once(self._token(stale=token))  # refused, so nothing was done: safe to try once more


def _expired(account) -> None:
    vault.update(account.id, problem="The sign-in has ended. Connect it again.")
    notifications.notify(f"{account.name} needs connecting again", "Open Workspace → Services.",
                         key=f"expired:{account.id}")


def _guard(service: Service, operation: str, access: str, work: Callable):
    """Run `work`, log how it went, and turn anything unexpected into a plain error."""
    try:
        result = work()
    except IntegrationError as error:
        audit.record(service.id, operation, access, error.code)
        if error.code == "expired":
            _expired(service.account)
        raise
    except Exception as error:  # an answer shaped other than expected
        logger.warning("%s %s: %s", service.id, operation, type(error).__name__)
        audit.record(service.id, operation, access, "error")
        unsure = " The change may or may not have happened." if access == WRITE else ""
        raise IntegrationError(f"{service.name} sent something unexpected.{unsure}",
                               "unknown_outcome" if unsure else "unavailable") from None
    audit.record(service.id, operation, access, "done")
    return result


def capability(service_id: str, operation: str):
    """The capability, or None when there is no such service or operation."""
    service = services().get(str(service_id or "").strip().lower())
    return service.capabilities.get(str(operation or "").strip().lower()) if service else None


def _checked(service_id: str, operation: str, args: dict) -> tuple:
    """(service, capability, the values it takes), or why it may not be used."""
    service = _service(service_id)
    found = service.capabilities.get(str(operation or "").strip().lower())
    if found is None:
        raise IntegrationError(f"{service.name} can: " + ", ".join(service.capabilities) + ".", "bad_request")
    allowed = level(service.id)
    if allowed == OFF:
        raise IntegrationError(f"{service.name} is not connected. The user can connect it in "
                               "Workspace → Services.", "not_connected")
    if found.access == WRITE and allowed != WRITE:
        raise IntegrationError(f"{service.name} is connected for reading only. The user can change that in "
                               "Workspace → Services.", "forbidden")
    values = {k: str(args[k]).strip() for k in (*found.params, "limit") if str(args.get(k) or "").strip()}
    missing = [k for k in found.required if k not in values]
    if missing:
        raise IntegrationError(f"{found.name} needs: {', '.join(missing)}.", "bad_request")
    return service, found, values


def execute(service_id: str, operation: str, args: dict) -> str:
    """Read only. A change goes through `prepare`, after the user's yes."""
    service, found, values = _checked(service_id, operation, args)
    if found.access != READ:
        raise IntegrationError("A change needs the user's yes on screen first.", "forbidden")
    return _guard(service, found.name, READ, lambda: found.run(Api(service), values))


def use(service_id: str, label: str, work: Callable):
    """`work(api)` for the app's own reading, checked and logged like any other read."""
    service = _service(service_id)
    if level(service.id) == OFF:
        raise IntegrationError(f"{service.name} is not connected.", "not_connected")
    return _guard(service, label, READ, lambda: work(Api(service)))


@dataclass
class Prepared:
    title: str
    lines: list
    perform: Callable[[], str]


def prepare(service_id: str, operation: str, args: dict) -> Prepared:
    """What a change would do, in lines to show, and the call that does exactly that."""
    service, found, values = _checked(service_id, operation, args)
    if found.access != WRITE:
        raise IntegrationError("That only reads.", "bad_request")
    lines, pinned = _guard(service, f"{found.name} (look up)", READ,
                           lambda: found.prepare(Api(service), dict(values)))

    def perform() -> str:
        _checked(service.id, found.name, args)  # still connected and still allowed
        return _guard(service, found.name, WRITE, lambda: found.run(Api(service), pinned))

    return Prepared(f"{service.name}: {found.name.replace('_', ' ')}", list(lines), perform)


# ── connecting ───────────────────────────────────────────────────────────────

def _scopes(account_id: str, levels: dict) -> list:
    account = accounts()[account_id]
    found = list(account.base_scopes)
    for service in of_account(account_id):
        found += service.scopes(levels.get(service.id, OFF))
    return list(dict.fromkeys(found))


def _missing_scopes(entry: dict, service: Service, wanted: str) -> list:
    """Permissions that level needs and the sign-in did not get. A pasted token says nothing about its own."""
    granted = entry.get("granted")
    if not granted or entry.get("method") == "token":
        return []
    short = {g.removeprefix(_GRAPH).lower() for g in granted}
    return [s for s in service.scopes(wanted) if s.removeprefix(_GRAPH).lower() not in short]


def connect(account_id: str, levels: dict, method: str, *, client_id: str = "", client_secret: str = "",
            token: str = "", open_browser=None, show_code=None, cancelled=lambda: False) -> str:
    """Sign in and keep the sign-in. Returns who is signed in."""
    account = accounts().get(account_id)
    if account is None:
        raise IntegrationError("There is no such account.", "bad_request")
    if method not in account.methods:
        raise IntegrationError(f"{account.name} does not connect that way.", "setup")
    mine = of_account(account_id)
    levels = {s.id: levels.get(s.id, OFF) if levels.get(s.id) in LEVELS else OFF for s in mine}
    chosen = [s for s in mine if levels[s.id] != OFF]
    if not chosen:
        raise IntegrationError("Choose what to connect: reading, or reading and changing.", "setup")
    client_id, client_secret, token = client_id.strip(), client_secret.strip(), token.strip()
    if method == "token":
        if not token or any(c.isspace() for c in token):
            raise IntegrationError("Paste the token.", "setup")
        signed = {"access_token": token}
    else:
        if not client_id or account.needs_secret and not client_secret:
            raise IntegrationError(account.setup, "setup")
        if method == "device":
            signed = oauth.device_sign_in(account, client_id, _scopes(account_id, levels), show_code,
                                          cancelled=cancelled)
        else:
            options = {"open_browser": open_browser} if open_browser else {}
            signed = oauth.sign_in(account, client_id, client_secret, _scopes(account_id, levels),
                                   cancelled=cancelled, **options)
    before = vault.load(account_id)
    vault.forget(account_id)
    vault.update(account_id, method=method, client_id=client_id, client_secret=client_secret, levels=levels,
                 connected_at=datetime.now().isoformat(timespec="seconds"), problem="", **signed)
    entry = vault.load(account_id)
    try:
        lacking = [s.name for s in chosen if _missing_scopes(entry, s, levels[s.id])]
        if lacking:
            raise IntegrationError(f"Not all permissions were given for: {', '.join(lacking)}. Connect again and "
                                   "allow them, or choose less.", "forbidden")
        identity = _guard(chosen[0], "connect", READ, lambda: chosen[0].check(Api(chosen[0])))
    except IntegrationError:
        vault.forget(account_id)
        if before:
            vault.update(account_id, **before)
        raise
    vault.update(account_id, identity=identity, checked=datetime.now().isoformat(timespec="seconds"), problem="")
    return identity


def set_level(service_id: str, wanted: str) -> None:
    """Less access takes effect at once; more than was signed in for needs connecting again."""
    service = _service(service_id)
    entry = vault.load(service.account.id)
    if not entry.get("access_token"):
        raise IntegrationError(f"{service.account.name} is not connected.", "not_connected")
    if wanted not in LEVELS:
        raise IntegrationError("Choose off, read or write.", "bad_request")
    if wanted != OFF and _missing_scopes(entry, service, wanted):
        raise IntegrationError(f"Connect {service.account.name} again to allow that for {service.name}.", "forbidden")
    vault.update(service.account.id, levels={**entry.get("levels", {}), service.id: wanted})
    audit.record(service.id, f"access set to {wanted}", READ, "done")


def health(account_id: str) -> tuple:
    """(working, what to show)."""
    chosen = [s for s in of_account(account_id) if level(s.id) != OFF]
    if not chosen:
        return False, "Not connected."
    service = chosen[0]
    try:
        identity = _guard(service, "health check", READ, lambda: service.check(Api(service)))
    except IntegrationError as error:
        if error.code != "expired":
            vault.update(account_id, problem=str(error))
        return False, str(error)
    vault.update(account_id, identity=identity, problem="", checked=datetime.now().isoformat(timespec="seconds"))
    return True, f"Working. Signed in as {identity}."


def disconnect(account_id: str) -> str:
    account = accounts().get(account_id)
    if account is None:
        raise IntegrationError("There is no such account.", "bad_request")
    entry = vault.load(account_id)
    note = ""
    token = entry.get("refresh_token") or entry.get("access_token")
    if token and account.revoke_url and entry.get("method") == "oauth":
        try:
            oauth._post(account, account.revoke_url, {"token": token})
        except IntegrationError:
            note = f" {account.name} could not be told; remove the app's access on its website too."
    elif token:
        note = f" To end the token itself, delete it on the {account.name} website."
    vault.forget(account_id)
    audit.record(account_id, "disconnect", READ, "done")
    return f"Disconnected {account.name}.{note}"


def describe() -> str:
    """What is connected and what can be asked of it, for the model and the planner."""
    lines = []
    for service in services().values():
        allowed = level(service.id)
        if allowed == OFF:
            continue
        for found in service.capabilities.values():
            if found.access == WRITE and allowed != WRITE:
                continue
            values = ", ".join(f"{p}{'*' if p in found.required else ''}" for p in found.params)
            lines.append(f"{service.id}.{found.name}({values}): {found.does}"
                         + (" [asks on screen]" if found.access == WRITE else ""))
    off = [s.id for s in services().values() if level(s.id) == OFF]
    if off:
        lines.append("Not connected: " + ", ".join(off) + ". The user connects them in Workspace → Services.")
    return "\n".join(lines)
