"""Access control of the web server: password for other computers, origin and host checks for everybody.

The app can write target variables and run Python scripts, so only trusted clients may use it:

- **Clients on this computer** (loopback addresses) need no password: the desktop window, a browser or a
  kiosk browser on the same machine. Only they may change the password and the external access.
- **Other computers** sign in with the password on the sign-in page; the browser then keeps a session
  cookie (HttpOnly, SameSite=Strict), one per sign-in, signed with a secret of this computer. It expires
  after the sign-in duration of the Settings (12 hours by default); then the password is asked again.
  Changing the password or "Sign out all devices" ends every sign-in. Without a password other computers
  are refused. Programs sign in with ``POST /login`` and keep the cookie. The signed-in devices seen
  recently are counted in memory (:class:`RemoteClients`) and shown on this computer, with the name the
  user gave at sign-in (a nickname to tell the devices apart: no user accounts, nothing is logged). One
  device can be signed out on its own; it is kept in a revocation list until its sign-in would expire.
- **Every client**: requests that change something and WebSocket connections must come from a page of
  this server (``Origin`` matches ``Host``), so other web sites cannot use the app through the browser.
  Requests that arrive on a loopback-only listener must use a loopback host name (DNS rebinding).

The password is stored as a salted PBKDF2 hash in the user configuration folder (``app_password.json``),
set in the Settings view or with ``pyx2cscope --set-password``.
"""

import asyncio
import base64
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
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, quote

PASSWORD_FILE = "app_password.json"
SECRET_FILE = "app_secret"
COOKIE_NAME = "pyx2cscope_session"
SESSION_SETTINGS_FILE = "app_sessions.json"
DEFAULT_SESSION_HOURS = 12.0       # a sign-in of another computer lasts this long, then the password is asked again
MIN_SESSION_HOURS = 0.25
MAX_SESSION_HOURS = 720.0          # 30 days
SECONDS_PER_HOUR = 3600
SESSION_ID_BYTES = 12
SESSION_CHECK_S = 5.0              # an open live connection of another computer re-checks its sign-in this often
ACTIVE_WINDOW_S = 300              # a device without live connection counts as active this long after a request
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
MAX_AGENT_LENGTH = 200
MAX_NAME_LENGTH = 40                 # name of a device of another computer, shown on this computer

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
.err{{color:#f85149}} label{{display:flex;flex-direction:column;gap:5px;font-size:13px}}
.note{{font-size:12px}}
@media (prefers-color-scheme: light){{body{{background:#f3f5f7;color:#1c2430}}form{{background:#fff;border-color:#d4dbe3}} p{{color:#5b6775}} input{{background:#fff;border-color:#c5cdd6}}}}
</style></head><body>
<form method="post" action="/login">
<h1 style="display:flex;align-items:center;gap:10px"><img src="/logo.png" width="40" height="40" alt="">Welcome to pyX2Cscope</h1>
<p>{text}</p>
{error}
{fields}
</form></body></html>"""
LOGIN_FIELDS = """<label>Your name<input type="text" name="name" placeholder="e.g. Anna or Lab PC 3" value="{name}"
 maxlength="40" required autocomplete="nickname"{focus_name}></label>
<label>Password<input type="password" name="password" placeholder="ask the person who runs pyX2Cscope"
 autocomplete="current-password" required{focus_password}></label>
<input type="hidden" name="next" value="{next}">
<button type="submit">Sign in</button>
<p class="note">Your name is only shown to the person at the bench computer, so they know who is connected.</p>"""
TEXT_SIGN_IN = "Enter your name and the password to connect to this bench."
TEXT_NO_NAME = "Please enter your name."
TEXT_WRONG_PASSWORD = "Wrong password. Ask the person at the bench computer for the right one."
TEXT_NO_PASSWORD = ("Access from other computers is not set up on this pyX2Cscope yet. Set a password in Settings "
                    "on the bench computer (or run pyx2cscope --set-password there).")


def clean_name(name: Optional[str]) -> str:
    """Return a device name fit for display: printable characters, single spaces, at most 40 characters."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(name or ""))
    return " ".join(text.split())[:MAX_NAME_LENGTH].strip()


def _encode_name(name: str) -> str:
    return base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_name(text: str) -> Optional[str]:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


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
        self._generation_cache = self._generation()
        self._revoked = self._load_revoked()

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

    # ------------------------------------------------------------------ settings: sign-in expiry, generation

    def _load_settings(self) -> dict:
        try:
            with open(os.path.join(self.folder, SESSION_SETTINGS_FILE), encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self, data: dict):
        os.makedirs(self.folder, exist_ok=True)
        _write_private(os.path.join(self.folder, SESSION_SETTINGS_FILE), json.dumps(data))

    @property
    def session_hours(self) -> float:
        """How long a sign-in of another computer lasts (hours)."""
        try:
            hours = float(self._load_settings().get("session_hours", DEFAULT_SESSION_HOURS))
        except (TypeError, ValueError):
            hours = DEFAULT_SESSION_HOURS
        return min(MAX_SESSION_HOURS, max(MIN_SESSION_HOURS, hours))

    def set_session_hours(self, hours: float):
        """Change how long new sign-ins last (signed-in devices keep their expiry).

        Raises:
            ValueError: If outside 0.25 ... 720 hours.
        """
        hours = float(hours)
        if not MIN_SESSION_HOURS <= hours <= MAX_SESSION_HOURS:
            raise ValueError(f"the sign-in duration must be {MIN_SESSION_HOURS} ... {MAX_SESSION_HOURS:g} hours")
        data = self._load_settings()
        data["session_hours"] = hours
        self._save_settings(data)

    def _generation(self) -> int:
        try:
            return int(self._load_settings().get("generation", 0))
        except (TypeError, ValueError):
            return 0

    def sign_out_all(self):
        """Invalidate every sign-in of other computers (the password stays)."""
        data = self._load_settings()
        data["generation"] = self._generation() + 1
        data["revoked"] = {}                       # the new generation ends them all anyway
        self._save_settings(data)
        with self._lock:
            self._generation_cache = data["generation"]
            self._revoked = {}

    def _load_revoked(self) -> Dict[str, int]:
        revoked = self._load_settings().get("revoked")
        now = time.time()
        if not isinstance(revoked, dict):
            return {}
        return {str(s): int(e) for s, e in revoked.items() if isinstance(e, (int, float)) and e > now}

    def sign_out(self, sid: str):
        """End one sign-in of another computer (until it would have expired); the others stay.

        Args:
            sid: The id of the sign-in (``id`` of :meth:`session_info` and of the device list).
        """
        now = time.time()
        expires = int(now + MAX_SESSION_HOURS * SECONDS_PER_HOUR)     # longer than any sign-in lasts
        with self._lock:
            revoked = {s: e for s, e in self._revoked.items() if e > now}
            revoked[sid] = expires
            self._revoked = revoked
        data = self._load_settings()
        data["revoked"] = revoked
        self._save_settings(data)

    # ------------------------------------------------------------------ session cookies

    def _signature(self, sid: str, expires: int, name: str = "") -> Optional[str]:
        stored = self._stored
        if not stored:
            return None
        with self._lock:
            generation = self._generation_cache
        message = f"session:{stored['hash']}:{generation}:{sid}:{expires}:{_encode_name(name)}".encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def new_session(self, name: str = "") -> Optional[tuple]:
        """Create the cookie of a new sign-in.

        Args:
            name: Name of the device, shown on this computer (part of the signed cookie).

        Returns:
            tuple: ``(cookie value, max age in seconds)``, or None without password.
        """
        name = clean_name(name)
        max_age = int(self.session_hours * SECONDS_PER_HOUR)
        sid = secrets.token_hex(SESSION_ID_BYTES)
        expires = int(time.time()) + max_age
        signature = self._signature(sid, expires, name)
        return (f"{sid}.{expires}.{_encode_name(name)}.{signature}", max_age) if signature else None

    def session_info(self, value: Optional[str]) -> Optional[dict]:
        """``{"id", "expires", "name"}`` of a valid, unexpired cookie; None otherwise.

        The signature covers the password hash, the sign-out generation and the name: changing the password
        or "Sign out all devices" ends every sign-in, and the name cannot be changed without signing in again.
        A device signed out on its own is refused until its sign-in would have expired.
        """
        try:
            sid, expires_text, name_text, signature = (value or "").split(".")
            expires = int(expires_text)
        except ValueError:
            return None
        name = _decode_name(name_text)
        expected = self._signature(sid, expires, name) if name is not None else None
        if not expected or not hmac.compare_digest(expected, signature) or expires <= time.time():
            return None
        with self._lock:
            if sid in self._revoked:
                return None
        return {"id": sid, "expires": expires, "name": name}

    def session_valid(self, value: Optional[str]) -> bool:
        """True if a cookie is a valid, unexpired sign-in."""
        return self.session_info(value) is not None


class RemoteClients:
    """Devices of other computers that are signed in and were seen recently (kept in memory only)."""

    def __init__(self, on_change: Optional[Callable[[], None]] = None):
        """Create an empty list.

        Args:
            on_change: Called when a device appears, disappears or opens/closes its live connection.
        """
        self._lock = threading.Lock()
        self._clients: Dict[str, dict] = {}
        self.on_change = on_change

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001 - only a notification
                logging.exception("remote clients notification failed")

    def seen(self, session: dict, address: str, agent: str):
        """A request of a signed-in device arrived."""
        new = False
        with self._lock:
            entry = self._clients.get(session["id"])
            if entry is None:
                entry = self._clients[session["id"]] = {"id": session["id"], "name": session.get("name", ""),
                                                         "address": address, "agent": agent,
                                                         "since": time.time(), "sockets": 0}
                new = True
            entry.update(last_seen=time.time(), expires=session["expires"], address=address)
        if new:
            self._changed()

    def socket(self, session: dict, address: str, agent: str, delta: int):
        """A live connection (WebSocket) of a signed-in device opened (+1) or closed (-1).

        A closing connection does not add the device again: after a sign-out it is gone from the list.
        """
        if delta > 0:
            self.seen(session, address, agent)
        with self._lock:
            entry = self._clients.get(session["id"])
            if entry:
                entry["sockets"] = max(0, entry["sockets"] + delta)
        self._changed()

    def forget(self, sid: Optional[str] = None):
        """Remove one device (or all) from the list."""
        with self._lock:
            if sid is None:
                self._clients.clear()
            else:
                self._clients.pop(sid, None)
        self._changed()

    def active(self) -> List[dict]:
        """Devices with an open live connection or a request in the last minutes, not expired."""
        now = time.time()
        with self._lock:
            for sid in [s for s, c in self._clients.items() if c["expires"] <= now]:
                del self._clients[sid]
            return [dict(c, connected=c["sockets"] > 0) for c in self._clients.values()
                    if c["sockets"] > 0 or now - c["last_seen"] < ACTIVE_WINDOW_S]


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

    def __init__(self, app, credentials: Credentials, sleep: Callable[[float], None] = time.sleep,
                 clients: Optional[RemoteClients] = None):
        """Wrap an ASGI application.

        Args:
            app: The application (FastAPI).
            credentials: The password store.
            sleep: Delay after a wrong password (tests pass a fake).
            clients: Where signed-in devices of other computers are counted.
        """
        self.app = app
        self.credentials = credentials
        self._sleep = sleep
        self.clients = clients or RemoteClients()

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
            session = self.credentials.session_info(self._cookie(headers))
            if session:
                self.clients.forget(session["id"])
            await self._redirect(send, "/", cookie="")
            return
        local = client_is_local(scope)
        session = None if local else self.credentials.session_info(self._cookie(headers))
        if local or session or any(path.startswith(p) for p in PUBLIC_PREFIXES):
            await self._pass_on(scope, receive, send, headers, local, session)
            return
        if websocket:
            await self._deny(scope, send, True, HTTP_UNAUTHORIZED, "sign in first")
        elif path.startswith("/api") or path == "/openapi.json":
            await self._json(send, HTTP_UNAUTHORIZED, {"detail": "sign in first"})
        else:
            await self._login_page(send, path)

    async def _pass_on(self, scope, receive, send, headers: dict, local: bool, session: Optional[dict]):
        """Hand an allowed request to the app; count the devices of other computers."""
        websocket = scope["type"] == "websocket"
        address = (scope.get("client") or ("?",))[0]
        agent = headers.get("user-agent", "")[:MAX_AGENT_LENGTH]
        if session and websocket:
            self.clients.socket(session, address, agent, +1)
        elif session:
            self.clients.seen(session, address, agent)
        token = LOCAL_REQUEST.set(local)
        try:
            if session and websocket:
                await self._live_socket(scope, receive, send, headers)
            else:
                await self.app(scope, receive, send)
        finally:
            LOCAL_REQUEST.reset(token)
            if session and websocket:
                self.clients.socket(session, address, agent, -1)

    async def _live_socket(self, scope, receive, send, headers: dict):
        """Run a WebSocket of another computer and close it when its sign-in expires or is ended."""
        ended = asyncio.Event()

        async def watch():
            while not ended.is_set():
                await asyncio.sleep(SESSION_CHECK_S)
                if not self.credentials.session_valid(self._cookie(headers)):
                    ended.set()

        async def guarded_receive():
            # the app waits here for the next message; a revoked sign-in ends the wait with a disconnect
            if ended.is_set():
                return {"type": "websocket.disconnect", "code": WS_CLOSE_UNAUTHORIZED}
            receiving = asyncio.ensure_future(receive())
            stopped = asyncio.ensure_future(ended.wait())
            done, _ = await asyncio.wait({receiving, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if receiving in done:
                stopped.cancel()
                return receiving.result()
            receiving.cancel()
            logging.info("closing the live connection of %s: sign-in ended", (scope.get("client") or ("?",))[0])
            try:
                await send({"type": "websocket.close", "code": WS_CLOSE_UNAUTHORIZED})
            except Exception:  # noqa: BLE001 - already closed
                pass
            return {"type": "websocket.disconnect", "code": WS_CLOSE_UNAUTHORIZED}

        watcher = asyncio.ensure_future(watch())
        try:
            await self.app(scope, guarded_receive, send)
        finally:
            ended.set()
            watcher.cancel()

    # ------------------------------------------------------------------ answers

    async def _redirect(self, send, target: str, cookie: Optional[str] = None, max_age: int = 0):
        headers = [(b"location", quote(target, safe="/?=&%").encode("latin-1")), (b"content-length", b"0")]
        if cookie is not None:
            age = max_age if cookie else 0
            value = f"{COOKIE_NAME}={cookie}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict"
            headers.append((b"set-cookie", value.encode("latin-1")))
        await send({"type": "http.response.start", "status": HTTP_SEE_OTHER, "headers": headers})
        await send({"type": "http.response.body", "body": b""})

    async def _json(self, send, status: int, data: dict):
        body = json.dumps(data).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    async def _login_page(self, send, next_path: str, error: str = "", name: str = ""):
        if self.credentials.password_set:
            # after a wrong password the name is filled in: the cursor goes to the password
            fields = LOGIN_FIELDS.format(next=html.escape(next_path or "/"), name=html.escape(name),
                                         focus_name="" if name else " autofocus",
                                         focus_password=" autofocus" if name else "")
            text = TEXT_SIGN_IN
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
        name = clean_name((form.get("name") or [""])[0])
        if not name and self.credentials.password_set:
            await self._login_page(send, next_path, error=TEXT_NO_NAME)
            return
        if await loop.run_in_executor(None, self.credentials.check, password):
            cookie, max_age = self.credentials.new_session(name)
            logging.info("signed in from %s as %r", (scope.get("client") or ("?",))[0], name)
            await self._redirect(send, next_path, cookie=cookie, max_age=max_age)
            return
        logging.warning("wrong password from %s", (scope.get("client") or ("?",))[0])
        await loop.run_in_executor(None, self._sleep, FAILED_LOGIN_DELAY_S)
        await self._login_page(send, next_path, error=TEXT_WRONG_PASSWORD if self.credentials.password_set else "",
                               name=name)
