"""OAuth 2.0 for a desktop app: the code flow with PKCE on a loopback address, and the device flow."""
from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from core.integrations import http
from core.integrations.base import Account, IntegrationError

WAIT_SECONDS = 180
_PAGE = (b"<!doctype html><meta charset=utf-8><title>Connected</title>"
         b"<body style='font:16px sans-serif;margin:3em'>You can close this page and go back to the app.")


def pkce() -> tuple:
    """(verifier, challenge)."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _post(account: Account, url: str, fields: dict) -> dict:
    host = urlsplit(url).hostname
    return http.request("POST", url, hosts=(host,), service=account.name,
                        headers={"Accept": "application/json"}, data=fields)


def _tokens(reply: dict, account: Account) -> dict:
    if not isinstance(reply, dict) or not reply.get("access_token"):
        raise IntegrationError(f"{account.name} did not give a sign-in.", "expired")
    out = {"access_token": str(reply["access_token"])}
    if reply.get("refresh_token"):
        out["refresh_token"] = str(reply["refresh_token"])
    if reply.get("expires_in"):
        out["expires_at"] = time.time() + float(reply["expires_in"])
    if reply.get("scope"):
        out["granted"] = sorted(str(reply["scope"]).replace(",", " ").split())
    return out


class _Callback(HTTPServer):
    """Waits for the browser to come back with the code. Listens on this PC only."""

    def __init__(self, state: str):
        self.state, self.code, self.error = state, "", ""
        self.got = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(handler):
                query = parse_qs(urlsplit(handler.path).query)
                answer = {key: values[0] for key, values in query.items()}
                if not secrets.compare_digest(answer.get("state", ""), self.state):
                    handler.send_response(404)  # not the sign-in that was started here
                    handler.end_headers()
                    return
                self.code, self.error = answer.get("code", ""), answer.get("error", "")
                handler.send_response(200)
                handler.send_header("Content-Type", "text/html; charset=utf-8")
                handler.end_headers()
                handler.wfile.write(_PAGE)
                self.got.set()

            def log_message(handler, *args):  # the address holds the code
                pass

        super().__init__(("127.0.0.1", 0), Handler)


def sign_in(account: Account, client_id: str, client_secret: str, scopes: list, *,
            open_browser=webbrowser.open, cancelled=lambda: False, timeout: float = WAIT_SECONDS) -> dict:
    """Open the service's own sign-in page and wait for the answer."""
    verifier, challenge = pkce()
    server = _Callback(secrets.token_urlsafe(24))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    try:
        redirect = f"http://{account.redirect_host}:{server.server_address[1]}"
        query = {"client_id": client_id, "redirect_uri": redirect, "response_type": "code",
                 "scope": " ".join(scopes), "state": server.state, "code_challenge": challenge,
                 "code_challenge_method": "S256", **dict(account.auth_extra)}
        if not open_browser(f"{account.authorize_url}?{urlencode(query)}"):
            raise IntegrationError("No browser could be opened for the sign-in.", "setup")
        deadline = time.monotonic() + timeout
        while not server.got.wait(0.1):
            if cancelled() or time.monotonic() > deadline:
                raise IntegrationError("The sign-in was not finished.", "not_connected")
    finally:
        server.shutdown()
        server.server_close()
    if server.error or not server.code:
        raise IntegrationError(f"{account.name} did not allow the connection.", "forbidden")
    fields = {"client_id": client_id, "code": server.code, "code_verifier": verifier,
              "grant_type": "authorization_code", "redirect_uri": redirect}
    if client_secret:
        fields["client_secret"] = client_secret
    return _tokens(_post(account, account.token_url, fields), account)


def refresh(account: Account, client_id: str, client_secret: str, refresh_token: str) -> dict:
    fields = {"client_id": client_id, "refresh_token": refresh_token, "grant_type": "refresh_token"}
    if client_secret:
        fields["client_secret"] = client_secret
    try:
        return _tokens(_post(account, account.token_url, fields), account)
    except IntegrationError as error:
        if error.code in ("bad_request", "forbidden", "expired"):  # revoked or expired for good
            raise IntegrationError(f"The {account.name} sign-in has ended. Connect it again.", "expired") from None
        raise


def device_sign_in(account: Account, client_id: str, scopes: list, show, *, cancelled=lambda: False,
                   sleep=time.sleep) -> dict:
    """`show(code, address)` tells the user what to type where; then wait until they have."""
    start = _post(account, account.device_url, {"client_id": client_id, "scope": " ".join(scopes)})
    if not isinstance(start, dict) or not start.get("device_code"):
        raise IntegrationError(f"{account.name} did not start the sign-in. Check the client ID.", "setup")
    show(start.get("user_code", ""), start.get("verification_uri", ""))
    interval = max(1, int(start.get("interval") or 5))
    deadline = time.monotonic() + float(start.get("expires_in") or 900)
    while time.monotonic() < deadline:
        for _ in range(interval * 2):
            if cancelled():
                raise IntegrationError("The sign-in was cancelled.", "not_connected")
            sleep(0.5)
        reply = _post(account, account.token_url, {
            "client_id": client_id, "device_code": start["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        if reply.get("access_token"):
            return _tokens(reply, account)
        if reply.get("error") == "slow_down":
            interval += 5
        elif reply.get("error") != "authorization_pending":
            raise IntegrationError(f"{account.name} did not allow the connection.", "forbidden")
    raise IntegrationError("The code ran out before it was entered.", "not_connected")
