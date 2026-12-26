"""
dashboard/server.py — control from the phone

A small web server for the phones in the same network. A one-time key, scanned or typed,
opens it; from then on the phone shows what the main window shows, and what is typed, said
or sent there reaches the assistant as if it came from the computer.

The page uses ordinary requests only. Safari on iPhones may refuse a WebSocket to a computer
that made its own certificate, even after the page itself was accepted. The certificate is
made on the first start; without the package for it, or if it cannot be made, this server
does not start, so nothing is ever sent unencrypted.

Install deps:  pip install fastapi uvicorn cryptography
"""

import asyncio
import json
import os
import re
import secrets
import socket
import string
import subprocess
import time
from collections import deque
from pathlib import Path

_DEPS_OK = False
try:
    from fastapi import Depends, FastAPI, HTTPException, Request
    from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, StreamingResponse
    import uvicorn
    _DEPS_OK = True
except ImportError:
    pass

from core.paths import CONFIG_DIR, resource_path

import sys as _sys
def _get_base_dir() -> Path:
    if getattr(_sys, "frozen", False):
        return Path(_sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR    = _get_base_dir()
STATIC_DIR  = resource_path("dashboard/static")
CERTS_DIR   = CONFIG_DIR / "certs"
PORT        = 8000
MAX_UPLOAD_MB = 500
HEARTBEAT   = 10      # seconds; the page takes a longer silence for a lost connection
BEHIND      = 400     # messages that wait for a phone at most


def _make_uploads_dir() -> Path:
    """Return (and create) the cross-platform uploads folder."""
    for candidate in [
        Path.home() / "Downloads" / "Assistant Worker Uploads",
        Path.home() / "Documents" / "Assistant Worker Uploads",
        Path.home() / "Downloads" / "JARVIS Uploads",
        Path.home() / "Documents" / "JARVIS Uploads",
        BASE_DIR / "uploads",
    ]:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return BASE_DIR / "uploads"


UPLOADS_DIR = _make_uploads_dir()

def _get_gemini_key() -> str | None:
    try:
        import json as _json
        with open(CONFIG_DIR / "api_keys.json", "r", encoding="utf-8") as f:
            return _json.load(f).get("gemini_api_key")
    except Exception:
        return None

_KEY_CHARS = [c for c in (string.ascii_uppercase + string.digits)
              if c not in ('O', 'I', 'L', '0', '1')]

_RULE = "Assistant Worker phone"
_OLD_RULES = ("JARVIS Dashboard Python", "JARVIS Dashboard Port 8000", "JARVIS Dashboard Port 8001")


def _system32(name: str) -> str:
    """The full path, so nothing of the same name elsewhere is run with administrator rights."""
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", name)


def _netsh_rule_exists(name: str) -> bool:
    try:
        r = subprocess.run([_system32("netsh.exe"), "advfirewall", "firewall", "show", "rule", f"name={name}"],
                           capture_output=True, text=True, errors="replace", timeout=5)
        return r.returncode == 0 and "No rules match" not in r.stdout
    except Exception:
        return False


def _firewall_commands(ports, exists) -> list:
    """netsh arguments that let the local network reach these ports, and take away what was wider."""
    commands = [["advfirewall", "firewall", "delete", "rule", f"name={name}"]
                for name in _OLD_RULES if exists(name)]
    if not exists(_RULE):
        commands.append(["advfirewall", "firewall", "add", "rule", f"name={_RULE}", "dir=in", "action=allow",
                         "protocol=TCP", f"localport={','.join(map(str, ports))}",
                         "remoteip=localsubnet", "profile=private,domain"])
    return commands


def _elevated_parameters(netsh: str, commands: list) -> str:
    """Everything on one `cmd` line: one question from Windows, and no script file that could be swapped.
    /d keeps cmd from running what the registry names for every start."""
    together = " & ".join(subprocess.list2cmdline([netsh, *command]) for command in commands)
    return f'/d /s /c "{together}"'


def _elevate(program: str, parameters: str) -> bool:
    """Run with administrator rights after Windows has asked. False if the answer was no."""
    import ctypes
    return int(ctypes.windll.shell32.ShellExecuteW(
        None, "runas", program, parameters, _system32(""), 0)) > 32


def _network_is_public() -> bool:
    try:
        r = subprocess.run(
            [_system32(os.path.join("WindowsPowerShell", "v1.0", "powershell.exe")), "-NoProfile",
             "-NonInteractive", "-Command", "(Get-NetConnectionProfile | "
             "Where-Object {$_.NetworkCategory -eq 'Public'} | Measure-Object).Count"],
            capture_output=True, text=True, errors="replace", timeout=6)
        return r.stdout.strip() not in ("", "0")
    except Exception:
        return False


def _open_windows_firewall(ports) -> str:
    """Let phones in the local network in. What the user should know about it, or ""."""
    notes = []
    try:
        netsh = _system32("netsh.exe")
        commands = _firewall_commands(ports, _netsh_rule_exists)
        done = all(subprocess.run([netsh, *command], capture_output=True, timeout=8).returncode == 0
                   for command in commands)  # succeeds at once when already administrator
        if not done and not _elevate(_system32("cmd.exe"), _elevated_parameters(netsh, commands)):
            notes.append("Windows did not allow the change to its firewall, so your phone may not get through.")
    except Exception as e:
        notes.append(f"The firewall could not be prepared, so your phone may not get through. {e}")
    if _network_is_public():  # never changed from here: it protects more than this app
        notes.append("Windows treats a network you are on as Public and keeps phones out of it. If it is "
                     "your own, set it to Private in Windows Settings > Network & internet.")
    return " ".join(notes)


def _ensure_network_access(ports) -> str:
    """Best effort: let phones reach these ports. Runs beside the server, never in front of its start.

    Windows : one rule for the local subnet on private and domain networks; Windows asks first.
    macOS   : osascript admin dialog if the Application Firewall is on.
    Linux   : pkexec GUI → sudo -n → prints manual command as fallback.
    """
    if _sys.platform == "win32":
        return _open_windows_firewall(ports)
    for port in ports:
        _open_unix_firewall(port)
    return ""


def _open_unix_firewall(port: int) -> None:
    import sys

    # ── macOS ─────────────────────────────────────────────────────────────────
    if sys.platform == "darwin":
        fw_ctl = "/usr/libexec/ApplicationFirewall/socketfilterfw"
        try:
            r = subprocess.run(
                [fw_ctl, "--getglobalstate"], capture_output=True, text=True, timeout=5,
            )
            if "disabled" in r.stdout.lower():
                return  # firewall off — nothing to do

            py = sys.executable
            listed = subprocess.run(
                [fw_ctl, "--listapps"], capture_output=True, text=True, timeout=5,
            )
            if py in listed.stdout:
                return  # already allowed

            print("[Dashboard] One-time network setup — enter your password in the macOS dialog.")
            subprocess.run(
                ["osascript", "-e",
                 f'do shell script "{fw_ctl} --add {py} && {fw_ctl} --unblockapp {py}"'
                 f' with administrator privileges'],
                timeout=60,
            )
        except Exception:
            pass  # macOS firewall is off by default — silent failure is fine
        return

    # ── Linux ─────────────────────────────────────────────────────────────────
    def _privileged(cmd: list[str]) -> bool:
        for prefix in (["pkexec"], ["sudo", "-n"]):
            try:
                r = subprocess.run(prefix + cmd, capture_output=True, timeout=30)
                if r.returncode == 0:
                    return True
            except Exception:
                pass
        return False

    try:  # ufw
        r = subprocess.run(["ufw", "status"], capture_output=True, text=True, timeout=5)
        if "active" in r.stdout.lower():
            if _privileged(["ufw", "allow", f"{port}/tcp"]):
                print(f"[Dashboard] ufw: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually:  sudo ufw allow {port}/tcp")
            return
    except FileNotFoundError:
        pass

    try:  # firewalld
        r = subprocess.run(
            ["firewall-cmd", "--state"], capture_output=True, text=True, timeout=5,
        )
        if "running" in r.stdout.lower():
            ok = (_privileged(["firewall-cmd", "--add-port", f"{port}/tcp", "--permanent"])
                  and _privileged(["firewall-cmd", "--reload"]))
            if ok:
                print(f"[Dashboard] firewalld: port {port} allowed.")
            else:
                print(f"[Dashboard] Run manually:  sudo firewall-cmd --add-port={port}/tcp --permanent && sudo firewall-cmd --reload")
            return
    except FileNotFoundError:
        pass

    try:  # iptables (not persistent but works until reboot)
        r = subprocess.run(["iptables", "-L", "INPUT", "-n"], capture_output=True, timeout=5)
        if r.returncode == 0:
            if _privileged(["iptables", "-A", "INPUT", "-p", "tcp", "--dport", str(port), "-j", "ACCEPT"]):
                print(f"[Dashboard] iptables: port {port} opened.")
            else:
                print(f"[Dashboard] Run manually:  sudo iptables -A INPUT -p tcp --dport {port} -j ACCEPT")
    except FileNotFoundError:
        pass  # no iptables means firewall is probably off — nothing to do


# ── helpers ───────────────────────────────────────────────────────────────────

def _local_ip() -> str:
    """Return the best LAN-facing IPv4 address, no internet required."""
    # Method 1: route trick (fast, works when internet is available)
    for probe in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.5)
            s.connect((probe, 80))
            ip = s.getsockname()[0]
            s.close()
            if not ip.startswith("127."):
                return ip
        except Exception:
            pass

    # Method 2: hostname resolution (works offline on most systems)
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if not ip.startswith("127."):
            return ip
    except Exception:
        pass

    # Method 3: enumerate all interfaces (fully offline, no external deps)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except Exception:
        pass

    return "127.0.0.1"


def _get_cert_paths() -> tuple[Path, Path]:
    return CERTS_DIR / "assistantworker.key", CERTS_DIR / "assistantworker.crt"


def _ensure_certs() -> bool:
    certs = CERTS_DIR
    key_p, crt_p = _get_cert_paths()
    if key_p.exists() and crt_p.exists():
        return True

    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        print("[Dashboard] cryptography is not installed, so no certificate can be made.")
        print("[Dashboard] Run:  pip install cryptography")
        return False

    try:
        certs.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        who = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "Assistant Worker Dashboard"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Assistant Worker"),
        ])

        # The SAN has to cover every address the phone might use: the LAN IP the
        # QR code encodes, plus localhost when testing on the machine itself.
        alt = [x509.DNSName("localhost"),
               x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
        try:
            lan = _local_ip()
            if not lan.startswith("127."):
                alt.append(x509.IPAddress(ipaddress.IPv4Address(lan)))
        except Exception:
            pass          # no LAN address resolvable — localhost entries still work

        # Timezone-aware UTC: datetime.utcnow() is deprecated from Python 3.12 on,
        # and the builder normalises aware values to UTC itself.
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(who)
            .issuer_name(who)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(key, hashes.SHA256())
        )

        key_p.write_bytes(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        crt_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

        try:
            import os as _os
            _os.chmod(key_p, 0o600)   # best effort — largely a no-op on Windows
        except Exception:
            pass

        print(f"[Dashboard] Generated a self-signed certificate for this machine: {certs}")
        return True
    except Exception as e:
        print(f"[Dashboard] Certificate generation failed ({e}).")
        return False


def _read(name: str) -> str:
    return (STATIC_DIR / name).read_text(encoding="utf-8")


def _safe_filename(raw: str) -> str:
    name = re.split(r"[/\\]", raw)[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(". ") or "upload"
    if re.match(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name, re.IGNORECASE):
        name = f"_{name}"  # Windows takes these for devices
    return name if len(name) <= 150 else name[:100] + name[-50:]


# ── DashboardServer ───────────────────────────────────────────────────────────

class DashboardServer:

    def __init__(self, name: str = "Assistant Worker"):
        if not _DEPS_OK:
            raise ImportError("fastapi and uvicorn are not installed")
        self.name                         = name
        self.home                         = dict   # () → greeting and outlook for a phone that opens its page
        self.on_connect                   = None   # () when a phone comes in
        self.on_control                   = None   # ("stop", "pause" or "continue") at once
        self.on_file                      = None   # (path) of a file that has arrived
        self.on_notice                    = None   # (text) the computer's user should read
        self._ip                          = _local_ip()
        self._pending_keys: dict[str, float] = {}  # one-time key → when it expires
        self._wrong_keys                  = 0      # tried since the last one was made
        self._tokens: set[str]            = set()  # one for each page that may ask for something
        self._devices: set[str]           = set()  # one for each phone, which keeps it to come back
        self._phones: set[asyncio.Queue]  = set()  # what each open page still has to get
        self._said: deque                 = deque(maxlen=100)
        self._now: dict[tuple, dict]      = {}     # the latest state, live words, task and question
        self._command_queue               = asyncio.Queue(maxsize=32)
        self._phone_audio_queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._uploads_dir                 = UPLOADS_DIR
        self.app                          = self._build_app()
        self._server = self._alias        = None
        self._alias_task                  = None   # kept, or it may be collected

    def running(self) -> bool:
        """The phone can connect now."""
        return self._server is not None and self._server.started

    # ── addresses and keys ────────────────────────────────────────────────

    def new_key(self, expiry_secs: int = 600) -> str:
        now = time.time()
        self._pending_keys = {k: v for k, v in self._pending_keys.items() if v > now}
        key = ''.join(secrets.choice(_KEY_CHARS) for _ in range(6))
        self._pending_keys[key] = now + expiry_secs
        self._wrong_keys = 0
        return key

    @staticmethod
    def _ssl_enabled() -> bool:
        key_p, crt_p = _get_cert_paths()
        return key_p.exists() and crt_p.exists()

    def get_url(self) -> str:
        proto = "https" if self._ssl_enabled() else "http"
        return f"{proto}://{self._ip}:{PORT}"

    def get_manual_url(self) -> str:
        """URL for manual browser entry. When HTTPS active, points to alias port (also HTTPS)."""
        return f"{self._ip}:{PORT + 1 if self._alias is not None and self._alias.started else PORT}"

    def _welcome(self, device: str) -> dict:
        """What a phone needs once it has shown that it may come in."""
        token = secrets.token_urlsafe(32)
        self._tokens.add(token)
        self._devices.add(device)
        if self.on_connect:
            self.on_connect()
        return {"ok": True, "token": token, "device_token": device}

    def sign_out(self) -> int:
        """Every phone is out: its sessions, its way back, what it had waiting, and its open page."""
        count = len(self._devices)
        for known in (self._devices, self._tokens, self._pending_keys):
            known.clear()
        for waiting in (self._command_queue, self._phone_audio_queue):
            while not waiting.empty():
                waiting.get_nowait()
        phones, self._phones = self._phones, set()
        for phone in phones:
            while not phone.empty():
                phone.get_nowait()
            phone.put_nowait({"type": "end"})
        return count

    # ── what the phones show ──────────────────────────────────────────────

    def show(self, message: dict) -> None:
        """Pass on what the window shows. A phone that comes later gets what was said, and how things are then."""
        kind, who = message["type"], message.get("speaker")
        if kind in ("log", "file_received"):
            self._said.append(message)
            self._now.pop(("caption", who), None)
        else:
            self._now[kind, who] = message
        for phone in list(self._phones):
            try:
                phone.put_nowait(message)
            except asyncio.QueueFull:  # it sleeps; when it comes back it gets everything anew
                self._phones.discard(phone)

    async def _follow(self):
        """One JSON object a line for as long as the page is open, and an empty line now and then."""
        def line(message):
            return json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        phone: asyncio.Queue = asyncio.Queue(maxsize=BEHIND)
        self._phones.add(phone)
        try:
            now = list(self._now.values())
            yield line({"type": "hello", "name": self.name, **self.home(), "said": list(self._said),
                        "max_mb": MAX_UPLOAD_MB})
            for message in now:
                yield line(message)
            while phone in self._phones or not phone.empty():
                try:
                    message = await asyncio.wait_for(phone.get(), HEARTBEAT)
                except asyncio.TimeoutError:
                    yield "\n"
                else:
                    yield line(message)
        finally:
            self._phones.discard(phone)

    async def _hang_up(self) -> None:
        """Let the open pages come to their end instead of cutting them off, which counts as an error."""
        phones, self._phones = self._phones, set()
        for phone in phones:
            if phone.empty():
                phone.put_nowait({"type": "end"})  # it is waiting, and sees now that it is over
        if phones:
            await asyncio.sleep(.1)

    # ── FastAPI app ───────────────────────────────────────────────────────

    def _build_app(self) -> "FastAPI":
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        async def known(req: Request) -> None:
            """Everyone but a phone that has come in is turned away."""
            if req.headers.get("authorization", "").removeprefix("Bearer ").strip() not in self._tokens:
                raise HTTPException(401)

        async def content(req: Request) -> dict:
            try:
                body = await req.json()
            except ValueError:
                body = None
            return body if isinstance(body, dict) else {}

        # ── Pages ─────────────────────────────────────────────────────────

        @app.get("/", response_class=HTMLResponse)
        async def index():
            # The page itself holds nothing: a browser does not send the token along when it
            # opens an address. Everything it shows comes from /api/events.
            return HTMLResponse(_read("app.html"))

        @app.get("/login", response_class=HTMLResponse)
        async def login_page():
            return HTMLResponse(_read("login.html"))

        @app.get("/static/{name}")
        async def shared(name: str):
            if name not in ("look.css", "line.js", "icon.png"):
                raise HTTPException(404)
            return FileResponse(str(STATIC_DIR / name), headers={"Cache-Control": "no-cache"})

        # ── Coming in ─────────────────────────────────────────────────────

        @app.post("/login")
        async def login(req: Request):
            key = str((await content(req)).get("pin", "")).strip().upper()
            if self._pending_keys.pop(key, 0) <= time.time():  # a key works once
                self._wrong_keys += 1
                if self._wrong_keys >= 20:  # somebody is guessing
                    self._pending_keys.clear()
                return JSONResponse({"ok": False}, status_code=401)
            return self._welcome(secrets.token_urlsafe(32))

        @app.post("/api/device-login")
        async def device_login(req: Request):
            """A phone that was here before comes back, for example in a new tab."""
            device = str((await content(req)).get("device_token", "")).strip()
            if device not in self._devices:
                return JSONResponse({"ok": False}, status_code=401)
            return self._welcome(device)

        @app.post("/api/revoke-devices")
        async def revoke_devices(_=Depends(known)):
            """Sign every phone out, this one too."""
            return {"ok": True, "revoked": self.sign_out()}

        # ── Both directions ───────────────────────────────────────────────

        @app.get("/api/events")
        async def events(_=Depends(known)):
            """Everything the window shows, as it happens."""
            return StreamingResponse(self._follow(), media_type="application/x-ndjson",
                                     headers={"Cache-Control": "no-store"})

        @app.post("/api/command")
        async def command(req: Request, _=Depends(known)):
            text = str((await content(req)).get("text") or "").strip()
            if text:
                await self._command_queue.put(text)
            return {"ok": True}

        @app.post("/api/control")
        async def control(req: Request, _=Depends(known)):
            """Passed on at once, ahead of every command that still waits."""
            word = (await content(req)).get("do")
            if word not in ("stop", "pause", "continue"):
                raise HTTPException(400)
            if self.on_control:
                self.on_control(word)
            return {"ok": True}

        @app.post("/api/voice")
        async def voice(req: Request, _=Depends(known)):
            """A piece of what the phone's microphone hears: 16-bit samples, 16,000 a second."""
            sound = await req.body()
            sound = sound[:len(sound) // 2 * 2]
            if sound and not self._phone_audio_queue.full():  # late sound is worth nothing
                self._phone_audio_queue.put_nowait(sound)
            return {"ok": True}

        # ── Files ─────────────────────────────────────────────────────────

        @app.post("/api/upload")
        async def upload(req: Request, name: str = "", _=Depends(known)):
            """The body is the file itself. A phone without a token is turned away before it is read."""
            safe = _safe_filename(name)
            stem, suffix = Path(safe).stem, Path(safe).suffix
            place, counter = self._uploads_dir / safe, 1
            while place.exists():
                place = self._uploads_dir / f"{stem}_{counter}{suffix}"
                counter += 1
            size = 0
            with open(place, "xb") as file:
                try:
                    async for chunk in req.stream():
                        size += len(chunk)
                        if size > MAX_UPLOAD_MB * 1024 * 1024:
                            raise HTTPException(413, f"Files can be up to {MAX_UPLOAD_MB} MB.")
                        file.write(chunk)
                except BaseException:  # the phone may also give up half-way
                    file.close()
                    place.unlink(missing_ok=True)
                    raise
            self.show({"type": "file_received", "name": place.name, "size": size})
            if self.on_file:
                self.on_file(str(place))
            return {"ok": True, "name": place.name, "size": size}

        @app.get("/api/files")
        async def list_files(_=Depends(known)):
            files = []
            try:
                for f in sorted(
                    (p for p in self._uploads_dir.iterdir() if p.is_file()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                ):
                    files.append({"name": f.name, "size": f.stat().st_size})
            except Exception:
                pass
            return {"files": files}

        @app.get("/uploads/{filename}")
        async def download_file(filename: str, token: str = ""):
            # Auth via query param — browser <a download> can't send custom headers
            if token.strip() not in self._tokens:
                raise HTTPException(401)
            path = self._uploads_dir / _safe_filename(filename)
            if not path.is_file():
                raise HTTPException(404)
            return FileResponse(str(path), filename=path.name)

        return app

    # ── serve ─────────────────────────────────────────────────────────────

    async def _serve_alias(self) -> None:
        """Second HTTPS server on PORT+1 sharing the same app and in-memory state.
        Chrome HTTPS-upgrades any bare IP:PORT the user types, so this port also needs TLS.
        User types IP:8001 → Chrome tries https → self-signed cert warning → accept once → done."""
        ssl_key, ssl_cert = _get_cert_paths()
        cfg = uvicorn.Config(
            self.app, host="0.0.0.0", port=PORT + 1, log_level="warning", lifespan="off",  # nosec B104 - phone control: TLS, off until started
            ssl_keyfile=str(ssl_key), ssl_certfile=str(ssl_cert),
        )
        print(f"[Dashboard] Manual entry:  {self._ip}:{PORT + 1}  (type in browser, accept cert once)")
        self._alias = uvicorn.Server(cfg)
        try:
            await self._alias.serve()
        except SystemExit:  # see serve()
            print(f"[Dashboard] Port {PORT + 1} is taken; only port {PORT} is served.")

    def _pass_on(self, opening) -> None:
        if not opening.cancelled() and opening.exception() is None and opening.result() and self.on_notice:
            self.on_notice(opening.result())

    async def serve(self) -> None:
        # Generate the TLS pair on first run so no private key ships in the repo. Without it
        # anyone in the network could read along and take over, so then there is no server.
        if not (_ensure_certs() and self._ssl_enabled()):
            raise OSError("The connection could not be encrypted (the package “cryptography” is needed "
                          "for that), so control from your phone was not started.")
        ssl_key, ssl_cert = _get_cert_paths()

        # The firewall is prepared beside this: the start does not wait for the answer to Windows.
        opening = asyncio.get_running_loop().run_in_executor(None, _ensure_network_access, (PORT, PORT + 1))
        opening.add_done_callback(self._pass_on)
        self._alias_task = asyncio.create_task(self._serve_alias())

        cfg = uvicorn.Config(
            self.app, host="0.0.0.0", port=PORT, log_level="warning", lifespan="off",  # nosec B104 - phone control: TLS, off until started
            ssl_keyfile=str(ssl_key), ssl_certfile=str(ssl_cert),
        )

        print(f"[Dashboard] https://{self._ip}:{PORT}")
        self._server = uvicorn.Server(cfg)
        try:
            await self._server.serve()
        except SystemExit:  # uvicorn's answer to a taken port. It would end the assistant's voice as well.
            raise OSError(f"Another program is using port {PORT}.") from None
        finally:
            await self._hang_up()
            if self._alias_task is not None:
                self._alias_task.cancel()
