"""Reading one web page safely.

Only http and https, never the PC itself or the home or office network (redirects included),
never more than a few megabytes, and nothing on the page is run. What comes back is text
somebody else wrote.
"""
from __future__ import annotations

import io
import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

MAX_BYTES = 3 * 1024 * 1024
REDIRECTS = 5
TIMEOUT = (8, 15)
DEADLINE = 30.0
AGENT = "Mozilla/5.0 (compatible; DesktopAssistant-Research/1.0)"
TYPES = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown", "application/pdf")


class FetchError(ValueError):
    """Why a page was not read."""


@dataclass
class Page:
    url: str
    title: str
    text: str
    published: str = ""


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast


def allowed(url: str) -> str:
    """`url` when it points out on the internet; FetchError otherwise."""
    parts = urlsplit(str(url).strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Only web addresses starting with http or https are read.")
    if parts.username or parts.password:
        raise FetchError("Addresses with a user name or password in them are not opened.")
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, parts.port or 443)}
    except (OSError, UnicodeError, ValueError):
        raise FetchError(f"{parts.hostname} could not be found.") from None
    if not addresses or not all(_public(address) for address in addresses):
        raise FetchError(f"{parts.hostname} is on this PC or a private network, so it was not opened.")
    return parts.geturl()


def _checked_session(url: str) -> requests.Session:
    """A session that also looks at the address it actually connected to, before sending anything.

    With a proxy set up, the connection goes to the proxy, which finds the site itself; then only
    the check in `allowed` applies.
    """
    session = requests.Session()
    if requests.utils.get_environ_proxies(url):
        return session
    from requests.adapters import HTTPAdapter
    from urllib3.connection import HTTPConnection, HTTPSConnection
    from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

    def checked(base):
        class Checked(base):
            def _new_conn(self):
                sock = super()._new_conn()
                if not _public(sock.getpeername()[0]):
                    sock.close()
                    raise FetchError("The address turned out to be on a private network.")
                return sock
        return Checked

    class Pool(HTTPConnectionPool):
        ConnectionCls = checked(HTTPConnection)

    class SecurePool(HTTPSConnectionPool):
        ConnectionCls = checked(HTTPSConnection)

    class Adapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {"http": Pool, "https": SecurePool}

    session.mount("http://", Adapter())
    session.mount("https://", Adapter())
    return session


def fetch(url: str) -> Page:
    started = time.monotonic()
    try:
        for _ in range(REDIRECTS + 1):
            url = allowed(url)
            with _checked_session(url) as session:
                with session.get(url, headers={"User-Agent": AGENT}, timeout=TIMEOUT, stream=True,
                                 allow_redirects=False) as response:
                    if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("location"):
                        url = urljoin(url, response.headers["location"])
                        continue
                    if response.status_code != 200:
                        raise FetchError(f"The site answered {response.status_code}.")
                    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    if kind and kind not in TYPES:
                        raise FetchError(f"Not a page that can be read ({kind}).")
                    data = bytearray()
                    for chunk in response.iter_content(65536):
                        data += chunk
                        if len(data) > MAX_BYTES:
                            raise FetchError("The page is too large.")
                        if time.monotonic() - started > DEADLINE:
                            raise FetchError("The page took too long.")
                    declared = response.encoding if "charset" in response.headers.get("content-type", "") else None
                    return read(url, bytes(data), kind, declared)
        raise FetchError("Too many redirects.")
    except requests.RequestException as error:
        raise FetchError(f"The page could not be reached ({type(error).__name__}).") from None


def read(url: str, data: bytes, kind: str, encoding: str | None = None) -> Page:
    """The readable text of a downloaded page or PDF."""
    if kind == "application/pdf" or data.startswith(b"%PDF"):
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                text = "\n".join(page.extract_text() or "" for page in pdf.pages[:40])
        except Exception as error:
            raise FetchError(f"The PDF could not be read ({type(error).__name__}).") from None
        return Page(url, url.rstrip("/").rsplit("/", 1)[-1], text)
    if kind in ("text/plain", "text/markdown"):
        return Page(url, url.rstrip("/").rsplit("/", 1)[-1], data.decode(encoding or "utf-8", errors="replace"))
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(data, "html.parser", from_encoding=encoding)
    title = " ".join((soup.title.get_text() if soup.title else "").split())[:200]
    published = ""
    for attribute, name in (("property", "article:published_time"), ("name", "date"),
                            ("itemprop", "datePublished"), ("property", "article:modified_time")):
        tag = soup.find(attrs={attribute: name})
        value = (tag.get("content") or tag.get("datetime") or "") if tag else ""
        if value[:4].isdigit():
            published = value[:10]
            break
    if not published:
        stamp = soup.find("time", attrs={"datetime": True})
        published = stamp["datetime"][:10] if stamp and stamp["datetime"][:4].isdigit() else ""
    for tag in soup(["script", "style", "noscript", "template", "nav", "header", "footer", "aside", "form", "svg",
                     "iframe", "button"]):
        tag.decompose()
    # What a reader cannot see is no part of the article, and is where planted instructions hide.
    for tag in soup.find_all(attrs={"hidden": True}) + soup.find_all(attrs={"aria-hidden": "true"}) + [
            t for t in soup.find_all(style=True)
            if "display:none" in t["style"].replace(" ", "").lower()
            or "visibility:hidden" in t["style"].replace(" ", "").lower()]:
        if not tag.decomposed:
            tag.decompose()
    body = soup.find("article") or soup.find("main") or soup.body or soup
    if len(body.get_text(strip=True)) < 400:
        body = soup.body or soup
    lines = (" ".join(line.split()) for line in body.get_text("\n").splitlines())
    return Page(url, title, "\n".join(line for line in lines if line), published)
