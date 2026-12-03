"""Access control of the web server.

The app can write target variables and run Python scripts, so only trusted clients may use it:

- **Clients on this computer** (loopback addresses) need no token: the desktop window, a browser or a
  kiosk browser on the same machine.
- **Other computers** need the access token. It is given once in the address (``/?token=...``) or on the
  login page, then kept in a cookie (HttpOnly, SameSite=Strict). Programs send it as
  ``Authorization: Bearer <token>``.
- **Every client**: requests that change something and WebSocket connections must come from a page of
  this server (``Origin`` matches ``Host``), so other web sites cannot use the app through the browser.
  While the server listens only on loopback, the ``Host`` header must be a loopback name (DNS rebinding).

The token is taken from ``--token``, the environment variable ``PYX2CSCOPE_TOKEN``, or else created once
and kept in the user configuration folder, so it stays the same after a restart.
"""

import asyncio
import hmac
import html
import ipaddress
import json
import logging
import os
import secrets
import time
from http.cookies import SimpleCookie
from typing import Callable, Iterable, Optional, Tuple
from urllib.parse import parse_qs, quote, urlencode

TOKEN_ENV = "PYX2CSCOPE_TOKEN"
TOKEN_FILE = "app_token"
COOKIE_NAME = "pyx2cscope_token"
COOKIE_MAX_AGE_S = 30 * 24 * 3600
TOKEN_BYTES = 24
FAILED_LOGIN_DELAY_S = 1.0
LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1", "[::1]")
# reachable without token (the login page needs the icon; the bundle holds no data)
PUBLIC_PREFIXES = ("/assets/", "/favicon.svg", "/favicon.ico", "/login")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
HTTP_SEE_OTHER = 303
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_FORBIDDEN = 4403
MAX_LOGIN_BODY = 4096

LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>pyX2Cscope - sign in</title><link rel="icon" href="/favicon.svg">
<style>
body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#0f1419;
color:#e6edf3;font:15px system-ui,sans-serif}}
form{{background:#161c23;border:1px solid #2a3542;border-radius:12px;padding:28px;width:340px;
display:flex;flex-direction:column;gap:14px}}
h1{{margin:0;font-size:19px}} p{{margin:0;color:#8b98a5;font-size:13px;line-height:1.45}}
input{{height:36px;padding:0 10px;border:1px solid #2a3542;border-radius:6px;background:#0f1419;color:inherit}}
button{{height:36px;border:0;border-radius:6px;background:#e2231a;color:#fff;font-weight:600;cursor:pointer}}
.err{{color:#f85149}}
</style></head><body>
<form method="post" action="/login">
<h1>pyX2Cscope</h1>
<p>This pyX2Cscope accepts other devices only with its access token. pyX2Cscope prints it when it starts.</p>
{error}
<input type="password" name="token" placeholder="Access token" autofocus autocomplete="current-password">
<input type="hidden" name="next" value="{next}">
<button type="submit">Sign in</button>
</form></body></html>"""


def config_token_file(folder: str) -> str:
    """Return the file that keeps the generated token.

    Args:
        folder: The user configuration folder.
    """
    return os.path.join(folder, TOKEN_FILE)


def load_or_create_token(folder: str, given: Optional[str] = None) -> Tuple[str, str]:
    """Return the access token and where it comes from.

    Args:
        folder: The user configuration folder (keeps a generated token).
        given: The token of the command line, if any.

    Returns:
        Tuple[str, str]: The token and its source (``"option"``, ``"environment"``, ``"file"``, ``"new"``).

    Raises:
        ValueError: If a given token is empty.
    """
    if given is not None:
        if not given.strip():
            raise ValueError("the access token must not be empty")
        return given.strip(), "option"
    env = os.environ.get(TOKEN_ENV, "").strip()
    if env:
        return env, "environment"
    path = config_token_file(folder)
    try:
        with open(path, encoding="utf-8") as f:
            token = f.read().strip()
        if token:
            return token, "file"
    except OSError:
        pass
    token = secrets.token_urlsafe(TOKEN_BYTES)
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return token, "new"


def is_loopback(address: Optional[str]) -> bool:
    """True for addresses of this computer (127.0.0.0/8, ::1, IPv4-mapped loopback).

    Args:
        address: The client address.
    """
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address == "localhost"
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def host_is_loopback(host: str) -> bool:
    """True if the server address only accepts clients of this computer.

    Args:
        host: The address the server listens on, e.g. ``localhost`` or ``0.0.0.0``.
    """
    return host in LOOPBACK_NAMES or is_loopback(host)


def _hostname(host_header: str) -> str:
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _headers(scope) -> dict:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


class AccessControl:
    """ASGI middleware: token for other computers, same-origin checks for everybody."""

    def __init__(self, app, token: Optional[str], loopback_only: bool,
                 sleep: Callable[[float], None] = time.sleep):
        """Wrap an ASGI application.

        Args:
            app: The application (FastAPI).
            token: The access token, or None if the server only listens on loopback.
            loopback_only: The server listens only on loopback (check the Host header).
            sleep: Delay after a wrong token (tests pass a fake).

        Raises:
            ValueError: If the server accepts other computers but has no token.
        """
        if not loopback_only and not token:
            raise ValueError("a server reachable from other computers needs an access token")
        self.app = app
        self.token = token
        self.loopback_only = loopback_only
        self._sleep = sleep

    # ------------------------------------------------------------------ checks

    def _valid(self, candidate: Optional[str]) -> bool:
        if not self.token or not candidate:
            return False
        return hmac.compare_digest(candidate.encode(), self.token.encode())

    def _presented_token(self, headers: dict) -> Optional[str]:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        cookie = SimpleCookie()
        try:
            cookie.load(headers.get("cookie", ""))
        except Exception:  # noqa: BLE001 - a broken cookie header is just no token
            return None
        morsel = cookie.get(COOKIE_NAME)
        return morsel.value if morsel else None

    def _origin_ok(self, headers: dict) -> bool:
        origin = headers.get("origin")
        if not origin:
            return True          # not sent by a browser page (programs, same-origin GET)
        host = headers.get("host", "")
        return origin.split("://", 1)[-1].rstrip("/").lower() == host.lower()

    def _host_ok(self, headers: dict) -> bool:
        if not self.loopback_only:
            return True
        return _hostname(headers.get("host", "localhost")) in LOOPBACK_NAMES

    # ------------------------------------------------------------------ ASGI

    async def __call__(self, scope, receive, send):
        """Check the request, then pass it on or answer it."""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        path = scope.get("path", "/")
        client = (scope.get("client") or (None, None))[0]
        websocket = scope["type"] == "websocket"
        method = scope.get("method", "GET")

        if not self._host_ok(headers):
            await self._deny(scope, send, websocket, HTTP_FORBIDDEN, "unknown host name")
            return
        if (websocket or method not in SAFE_METHODS) and not self._origin_ok(headers):
            await self._deny(scope, send, websocket, HTTP_FORBIDDEN, "request from another web site")
            return
        if path == "/login" and method == "POST" and self.token is not None:
            await self._login(scope, receive, send)
            return
        public = any(path == p or path.startswith(p) for p in PUBLIC_PREFIXES) and path != "/login"
        if (is_loopback(client) or self.token is None or public
                or self._valid(self._presented_token(headers))):
            await self.app(scope, receive, send)
            return
        await self._remote_without_token(scope, send, path, websocket)

    async def _remote_without_token(self, scope, send, path: str, websocket: bool):
        """Answer a client of another computer that sent no valid token yet: token in the address, or refusal."""
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        if not websocket and self._valid((query.get("token") or [None])[0]):
            rest = {k: v for k, v in query.items() if k != "token"}
            target = path + ("?" + urlencode(rest, doseq=True) if rest else "")
            await self._redirect(send, target, set_cookie=True)
            return
        if websocket:
            await self._deny(scope, send, True, HTTP_UNAUTHORIZED, "access token needed")
        elif path.startswith("/api") or path in ("/openapi.json",):
            await self._json(send, HTTP_UNAUTHORIZED, {"detail": "access token needed"})
        else:
            await self._login_page(send, path, error="")

    # ------------------------------------------------------------------ answers

    def _cookie_header(self) -> Tuple[bytes, bytes]:
        value = (f"{COOKIE_NAME}={self.token}; Path=/; Max-Age={COOKIE_MAX_AGE_S}; HttpOnly; SameSite=Strict")
        return b"set-cookie", value.encode("latin-1")

    async def _redirect(self, send, target: str, set_cookie: bool = False):
        headers = [(b"location", quote(target, safe="/?=&%").encode("latin-1")), (b"content-length", b"0")]
        if set_cookie:
            headers.append(self._cookie_header())
        await send({"type": "http.response.start", "status": HTTP_SEE_OTHER, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    async def _json(self, send, status: int, data: dict):
        body = json.dumps(data).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def _login_page(self, send, next_path: str, error: str, status: int = HTTP_UNAUTHORIZED):
        error_html = f'<p class="err">{html.escape(error)}</p>' if error else ""
        body = LOGIN_PAGE.format(error=error_html, next=html.escape(next_path or "/")).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"text/html; charset=utf-8"),
                                (b"content-length", str(len(body)).encode()), (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})

    async def _deny(self, scope, send, websocket: bool, status: int, message: str):
        logging.warning("refused %s %s from %s: %s", scope["type"], scope.get("path"),
                        (scope.get("client") or ("?",))[0], message)
        if websocket:
            code = WS_CLOSE_UNAUTHORIZED if status == HTTP_UNAUTHORIZED else WS_CLOSE_FORBIDDEN
            await send({"type": "websocket.close", "code": code})
        else:
            await self._json(send, status, {"detail": message})

    async def _login(self, scope, receive, send):
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if len(body) > MAX_LOGIN_BODY or not message.get("more_body"):
                break
        form = parse_qs(body[:MAX_LOGIN_BODY].decode("utf-8", "replace"))
        next_path = (form.get("next") or ["/"])[0]
        if not next_path.startswith("/") or next_path.startswith("//"):
            next_path = "/"
        if self._valid((form.get("token") or [""])[0]):
            await self._redirect(send, next_path, set_cookie=True)
            return
        logging.warning("wrong access token from %s", (scope.get("client") or ("?",))[0])
        await asyncio.get_running_loop().run_in_executor(None, self._sleep, FAILED_LOGIN_DELAY_S)
        await self._login_page(send, next_path, error="Wrong access token.")


def access_urls(host: str, port: int, token: str, path: str = "/") -> Iterable[str]:
    """Return the addresses to open from other devices, with the token.

    Args:
        host: The address the server listens on.
        port: The port.
        token: The access token.
        path: ``/`` or ``/dashboard``.
    """
    import socket

    names = []
    if host in ("0.0.0.0", "::", ""):
        names.append(socket.gethostname())
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                address = info[4][0]
                if not address.startswith("127.") and address not in names:
                    names.append(address)
        except OSError:
            pass
    else:
        names.append(host)
    return [f"http://{name}:{port}{path}?token={quote(token)}" for name in names]
