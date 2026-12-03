"""Access control of the web server: password for other computers, origin and host checks for everybody.

The app can write target variables and run Python scripts, so only trusted clients may use it:

- **Clients on this computer** (loopback addresses) need no password: the desktop window, a browser or a
  kiosk browser on the same machine. Only they may change the password and the external access.
- **Other computers** sign in with the password on the sign-in page; the browser then keeps a session
  cookie (HttpOnly, SameSite=Strict). Changing the password signs every device out. Without a password
  other computers are refused. Programs sign in with ``POST /login`` and keep the cookie.
- **Every client**: requests that change something and WebSocket connections must come from a page of
  this server (``Origin`` matches ``Host``), so other web sites cannot use the app through the browser.
  Requests that arrive on a loopback-only listener must use a loopback host name (DNS rebinding).

The password is stored as a salted PBKDF2 hash in the user configuration folder (``app_password.json``),
set in the Settings view or with ``pyx2cscope --set-password``.
"""

import asyncio
import contextvars
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import secrets
import threading
import time
from http.cookies import SimpleCookie
from typing import Callable, Optional
from urllib.parse import parse_qs, quote

PASSWORD_FILE = "app_password.json"
SECRET_FILE = "app_secret"
COOKIE_NAME = "pyx2cscope_session"
COOKIE_MAX_AGE_S = 30 * 24 * 3600
PBKDF2_ITERATIONS = 200_000
SALT_BYTES = 16
SECRET_BYTES = 32
MIN_PASSWORD_LENGTH = 6
FAILED_LOGIN_DELAY_S = 1.0
LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1", "[::1]")
PUBLIC_PREFIXES = ("/assets/", "/logo.png", "/favicon.ico")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
HTTP_SEE_OTHER = 303
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_FORBIDDEN = 4403
MAX_LOGIN_BODY = 4096

LOGIN_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>pyX2Cscope - sign in</title><link rel="icon" href="/logo.png">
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
<h1 style="display:flex;align-items:center;gap:10px"><img src="/logo.png" width="40" height="40" alt="">pyX2Cscope</h1>
<p>{text}</p>
{error}
{fields}
</form></body></html>"""
LOGIN_FIELDS = """<input type="password" name="password" placeholder="Password" autofocus autocomplete="current-password">
<input type="hidden" name="next" value="{next}">
<button type="submit">Sign in</button>"""
TEXT_SIGN_IN = "Sign in with the password of this pyX2Cscope. It is set in the Settings view on the computer that runs it."
TEXT_NO_PASSWORD = ("Access from other computers is not set up: set a password in the Settings view on the "
                    "computer that runs pyX2Cscope (or run pyx2cscope --set-password there).")


def hash_password(password: str, salt: Optional[bytes] = None, iterations: int = PBKDF2_ITERATIONS) -> dict:
    """Return the stored form of a password (salted PBKDF2-SHA256).

    Args:
        password: The password.
        salt: The salt; a new random one if None.
        iterations: PBKDF2 iterations.
    """
    salt = salt or secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return {"algorithm": "pbkdf2_sha256", "iterations": iterations, "salt": salt.hex(), "hash": digest.hex()}


def verify_password(password: str, stored: Optional[dict]) -> bool:
    """True if the password matches the stored hash.

    Args:
        password: The password to check.
        stored: As returned by :func:`hash_password`, or None.
    """
    if not stored or not password:
        return False
    try:
        expected = hash_password(password, bytes.fromhex(stored["salt"]), int(stored["iterations"]))["hash"]
    except (KeyError, ValueError):
        return False
    return hmac.compare_digest(expected, stored["hash"])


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
    """True if a listen address only accepts clients of this computer.

    Args:
        host: The address, e.g. ``localhost`` or ``0.0.0.0``.
    """
    return host in LOOPBACK_NAMES or is_loopback(host)


class Credentials:
    """The password hash and the cookie secret, kept in the user configuration folder."""

    def __init__(self, folder: str):
        """Load the stored password (if any) and the cookie secret (created if missing).

        Args:
            folder: The user configuration folder.
        """
        self.folder = folder
        self._lock = threading.Lock()
        self._stored = self._load()
        self._secret = self._load_secret()

    @property
    def path(self) -> str:
        """The file with the password hash."""
        return os.path.join(self.folder, PASSWORD_FILE)

    def _load(self) -> Optional[dict]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) and data.get("hash") else None
        except (OSError, ValueError):
            return None

    def _load_secret(self) -> bytes:
        path = os.path.join(self.folder, SECRET_FILE)
        try:
            with open(path, encoding="utf-8") as f:
                return bytes.fromhex(f.read().strip())
        except (OSError, ValueError):
            secret = secrets.token_bytes(SECRET_BYTES)
            os.makedirs(self.folder, exist_ok=True)
            _write_private(path, secret.hex())
            return secret

    @property
    def password_set(self) -> bool:
        """True if a password is set."""
        return self._stored is not None

    def set_password(self, password: str):
        """Store a new password (signs every device out).

        Args:
            password: The new password.

        Raises:
            ValueError: If it is shorter than 6 characters.
        """
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"the password needs at least {MIN_PASSWORD_LENGTH} characters")
        stored = hash_password(password)
        os.makedirs(self.folder, exist_ok=True)
        _write_private(self.path, json.dumps(stored))
        with self._lock:
            self._stored = stored

    def clear_password(self):
        """Remove the password: other computers are refused afterwards."""
        with self._lock:
            self._stored = None
        try:
            os.remove(self.path)
        except OSError:
            pass

    def check(self, password: str) -> bool:
        """True if the password is right."""
        return verify_password(password, self._stored)

    def session_value(self) -> Optional[str]:
        """The cookie value of a signed-in device; it changes with the password (None without password)."""
        stored = self._stored
        if not stored:
            return None
        return hmac.new(self._secret, ("session:" + stored["hash"]).encode(), hashlib.sha256).hexdigest()

    def session_valid(self, value: Optional[str]) -> bool:
        """True if a cookie value belongs to the current password."""
        expected = self.session_value()
        return bool(expected and value) and hmac.compare_digest(expected, value)


# True while a request of this computer is handled (also for calls that are not requests, e.g. at start)
LOCAL_REQUEST: contextvars.ContextVar = contextvars.ContextVar("pyx2cscope_local_request", default=True)


def request_is_local() -> bool:
    """True if the current request comes from this computer (or no request is handled)."""
    return LOCAL_REQUEST.get()


def _write_private(path: str, text: str):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _hostname(host_header: str) -> str:
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _headers(scope) -> dict:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def client_is_local(scope) -> bool:
    """True if the request comes from this computer.

    Args:
        scope: The ASGI scope (or ``request.scope``).
    """
    return is_loopback((scope.get("client") or (None, None))[0])


class AccessControl:
    """ASGI middleware: password for other computers, same-origin and host checks for everybody."""

    def __init__(self, app, credentials: Credentials, sleep: Callable[[float], None] = time.sleep):
        """Wrap an ASGI application.

        Args:
            app: The application (FastAPI).
            credentials: The password store.
            sleep: Delay after a wrong password (tests pass a fake).
        """
        self.app = app
        self.credentials = credentials
        self._sleep = sleep

    def _cookie(self, headers: dict) -> Optional[str]:
        cookie = SimpleCookie()
        try:
            cookie.load(headers.get("cookie", ""))
        except Exception:  # noqa: BLE001 - a broken cookie header is just no cookie
            return None
        morsel = cookie.get(COOKIE_NAME)
        return morsel.value if morsel else None

    @staticmethod
    def _origin_ok(headers: dict) -> bool:
        origin = headers.get("origin")
        if not origin:
            return True          # not sent by a browser page (programs, same-origin GET)
        return origin.split("://", 1)[-1].rstrip("/").lower() == headers.get("host", "").lower()

    @staticmethod
    def _host_ok(scope, headers: dict) -> bool:
        server = (scope.get("server") or ("127.0.0.1", 0))[0]
        if not host_is_loopback(str(server)):
            return True          # this listener accepts other computers: any host name
        return _hostname(headers.get("host", "localhost")) in LOOPBACK_NAMES

    async def __call__(self, scope, receive, send):
        """Check the request, then pass it on or answer it."""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        path = scope.get("path", "/")
        websocket = scope["type"] == "websocket"
        method = scope.get("method", "GET")

        if not self._host_ok(scope, headers):
            await self._deny(scope, send, websocket, HTTP_FORBIDDEN, "unknown host name")
            return
        if (websocket or method not in SAFE_METHODS) and not self._origin_ok(headers):
            await self._deny(scope, send, websocket, HTTP_FORBIDDEN, "request from another web site")
            return
        if path == "/login" and method == "POST":
            await self._login(scope, receive, send)
            return
        if path == "/logout":
            await self._redirect(send, "/", cookie="")
            return
        local = client_is_local(scope)
        if (local or any(path.startswith(p) for p in PUBLIC_PREFIXES)
                or self.credentials.session_valid(self._cookie(headers))):
            token = LOCAL_REQUEST.set(local)
            try:
                await self.app(scope, receive, send)
            finally:
                LOCAL_REQUEST.reset(token)
            return
        if websocket:
            await self._deny(scope, send, True, HTTP_UNAUTHORIZED, "sign in first")
        elif path.startswith("/api") or path == "/openapi.json":
            await self._json(send, HTTP_UNAUTHORIZED, {"detail": "sign in first"})
        else:
            await self._login_page(send, path)

    # ------------------------------------------------------------------ answers

    async def _redirect(self, send, target: str, cookie: Optional[str] = None):
        headers = [(b"location", quote(target, safe="/?=&%").encode("latin-1")), (b"content-length", b"0")]
        if cookie is not None:
            age = COOKIE_MAX_AGE_S if cookie else 0
            value = f"{COOKIE_NAME}={cookie}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict"
            headers.append((b"set-cookie", value.encode("latin-1")))
        await send({"type": "http.response.start", "status": HTTP_SEE_OTHER, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    async def _json(self, send, status: int, data: dict):
        body = json.dumps(data).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def _login_page(self, send, next_path: str, error: str = ""):
        if self.credentials.password_set:
            text, fields = TEXT_SIGN_IN, LOGIN_FIELDS.format(next=html.escape(next_path or "/"))
        else:
            text, fields = TEXT_NO_PASSWORD, ""
        error_html = f'<p class="err">{html.escape(error)}</p>' if error else ""
        body = LOGIN_PAGE.format(text=html.escape(text), error=error_html, fields=fields).encode()
        await send({"type": "http.response.start", "status": HTTP_UNAUTHORIZED,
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
        loop = asyncio.get_running_loop()
        password = (form.get("password") or [""])[0]
        if await loop.run_in_executor(None, self.credentials.check, password):
            await self._redirect(send, next_path, cookie=self.credentials.session_value())
            return
        logging.warning("wrong password from %s", (scope.get("client") or ("?",))[0])
        await loop.run_in_executor(None, self._sleep, FAILED_LOGIN_DELAY_S)
        await self._login_page(send, next_path, error="Wrong password." if self.credentials.password_set else "")
