"""Tests of the access control (pyx2cscope.app.auth) and the external access (pyx2cscope.app.remote)."""

import os
import socket

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from pyx2cscope.app import auth  # noqa: E402
from pyx2cscope.app.core import AppCore  # noqa: E402
from pyx2cscope.app.files import FileAccess  # noqa: E402
from pyx2cscope.app.remote import RemoteAccess  # noqa: E402
from pyx2cscope.app.server import create_app  # noqa: E402
from tests.utils.fake_x2cscope import FakeX2CScope  # noqa: E402

PASSWORD = "s3cret-pass"
NAME = "Anna (lab PC)"
HTTP_OK = 200
HTTP_BAD_REQUEST = 400
HTTP_SEE_OTHER = 303
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_UNPROCESSABLE = 422
REMOTE = ("192.168.1.20", 50000)
LOCAL = ("127.0.0.1", 50000)
EXTERNAL_SERVER = ("0.0.0.0", 5000)


@pytest.fixture
def core(tmp_path):
    """A backend with a fake target."""
    core = AppCore(roots=[str(tmp_path)], config_folder=str(tmp_path / "config"),
                   scope_factory=lambda **kw: FakeX2CScope(**kw))
    yield core
    core.shutdown()


@pytest.fixture
def remote(tmp_path):
    """External access settings in tmp_path, with the password set."""
    credentials = auth.Credentials(str(tmp_path / "config"))
    credentials.set_password(PASSWORD)
    return RemoteAccess(str(tmp_path / "config"), credentials, main_host="127.0.0.1", main_port=5000)


def client_for(core, tmp_path, remote, client, server=EXTERNAL_SERVER, base_url="http://testserver"):
    """Return a test client connecting from `client` to the listener `server`."""
    app = create_app(core, static_dir=tmp_path / "nostatic", remote=remote)
    app.user_middleware[0].kwargs["sleep"] = lambda _s: None   # no delay after wrong passwords
    c = TestClient(app, client=client, base_url=base_url, follow_redirects=False)
    c.app_server = server
    original = c.app

    async def with_server(scope, receive, send):
        scope["server"] = server
        await original(scope, receive, send)

    c.app = with_server
    c._transport.app = with_server  # noqa: SLF001 - set the listener address of the requests
    return c


def test_remote_client_needs_to_sign_in(core, tmp_path, remote):
    """Other computers get 401 for the API and the sign-in page for pages."""
    with client_for(core, tmp_path, remote, REMOTE) as c:
        assert c.get("/api/status").status_code == HTTP_UNAUTHORIZED
        page = c.get("/")
        assert page.status_code == HTTP_UNAUTHORIZED and 'name="password"' in page.text
        assert c.get("/logo.png").status_code != HTTP_UNAUTHORIZED     # public


def test_sign_in_with_password(core, tmp_path, remote):
    """The right password sets a session cookie and returns to the page; wrong ones are refused."""
    with client_for(core, tmp_path, remote, REMOTE) as c:
        wrong = c.post("/login", data={"name": NAME, "password": "nope", "next": "/"})
        assert wrong.status_code == HTTP_UNAUTHORIZED and "Wrong password" in wrong.text
        ok = c.post("/login", data={"name": NAME, "password": PASSWORD, "next": "/dashboard"})
        assert ok.status_code == HTTP_SEE_OTHER and ok.headers["location"] == "/dashboard"
        cookie = ok.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and PASSWORD not in cookie
        assert c.get("/api/status").status_code == HTTP_OK
        evil = c.post("/login", data={"name": NAME, "password": PASSWORD, "next": "//evil.example"})
        assert evil.headers["location"] == "/"


def test_new_password_signs_devices_out(core, tmp_path, remote):
    """Changing the password invalidates the cookies of signed-in devices."""
    with client_for(core, tmp_path, remote, REMOTE) as c:
        c.post("/login", data={"name": NAME, "password": PASSWORD})
        assert c.get("/api/status").status_code == HTTP_OK
        remote.credentials.set_password("another-pass")
        assert c.get("/api/status").status_code == HTTP_UNAUTHORIZED


def test_without_password_other_computers_are_refused(core, tmp_path, remote):
    """No password: the page explains how to set one, and no password is accepted."""
    remote.credentials.clear_password()
    with client_for(core, tmp_path, remote, REMOTE) as c:
        page = c.get("/")
        assert "not set up" in page.text and 'name="password"' not in page.text
        assert c.post("/login", data={"password": ""}).status_code == HTTP_UNAUTHORIZED


def test_websocket_needs_sign_in(core, tmp_path, remote):
    """The WebSocket of other computers is closed before signing in."""
    with client_for(core, tmp_path, remote, REMOTE) as c:
        with pytest.raises(Exception), c.websocket_connect("ws://testserver/ws") as ws:  # noqa: B017, PT011
            ws.receive_text()
        c.post("/login", data={"name": NAME, "password": PASSWORD})
        with c.websocket_connect("ws://testserver/ws") as ws:
            assert ws.receive_json()["topic"]


def test_local_clients_need_no_password_and_may_change_settings(core, tmp_path, remote):
    """This computer needs no password; only it may change the password and the external access."""
    with client_for(core, tmp_path, remote, LOCAL, server=("127.0.0.1", 5000), base_url="http://localhost") as c:
        assert c.get("/api/status").status_code == HTTP_OK
        assert c.get("/api/remote").json()["local"] is True
        assert c.put("/api/remote/password", json={"password": "short"}).status_code == HTTP_UNPROCESSABLE
        assert c.put("/api/remote/password", json={"password": "a-new-password"}).status_code == HTTP_OK
    assert remote.credentials.check("a-new-password")
    with client_for(core, tmp_path, remote, REMOTE) as c:
        c.post("/login", data={"name": NAME, "password": "a-new-password"})
        assert c.get("/api/remote").json()["local"] is False
        assert c.put("/api/remote", json={"enabled": False}).status_code == HTTP_FORBIDDEN
        assert c.delete("/api/remote/password").status_code == HTTP_FORBIDDEN
        assert c.get("/api/info").json()["desktop"] is False


def test_other_web_sites_are_refused(core, tmp_path, remote):
    """Changes and WebSockets from pages of other origins are refused, also locally."""
    with client_for(core, tmp_path, remote, LOCAL, server=("127.0.0.1", 5000), base_url="http://localhost:5000") as c:
        evil = {"Origin": "http://evil.example"}
        assert c.post("/api/disconnect", headers=evil).status_code == HTTP_FORBIDDEN
        assert c.post("/api/disconnect", headers={"Origin": "http://localhost:5000"}).status_code == HTTP_OK
        with pytest.raises(Exception), c.websocket_connect("ws://localhost:5000/ws", headers=evil) as ws:  # noqa: B017, PT011
            ws.receive_text()


def test_loopback_listener_checks_the_host_name(core, tmp_path, remote):
    """DNS rebinding: requests on a loopback listener need a loopback host name."""
    with client_for(core, tmp_path, remote, LOCAL, server=("127.0.0.1", 5000), base_url="http://attacker.example") as c:
        assert c.get("/api/status").status_code == HTTP_FORBIDDEN
    with client_for(core, tmp_path, remote, LOCAL, server=("127.0.0.1", 5000), base_url="http://127.0.0.1:5000") as c:
        assert c.get("/api/status").status_code == HTTP_OK


def test_password_hash():
    """The password is stored salted and hashed."""
    stored = auth.hash_password(PASSWORD)
    assert PASSWORD not in str(stored)
    assert auth.verify_password(PASSWORD, stored) and not auth.verify_password("x", stored)
    assert auth.hash_password(PASSWORD)["hash"] != stored["hash"]      # new salt each time


def test_loopback_detection():
    """Loopback addresses and host names."""
    assert auth.is_loopback("127.0.0.1") and auth.is_loopback("::1") and auth.is_loopback("::ffff:127.0.0.1")
    assert not auth.is_loopback("192.168.0.5") and not auth.is_loopback(None)
    assert auth.host_is_loopback("localhost") and not auth.host_is_loopback("0.0.0.0")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_external_access_switched_on_and_off_at_runtime(core, tmp_path, remote):
    """Enabling starts a real listener on all addresses; disabling stops it; the choice is kept."""
    port = _free_port()
    with pytest.raises(ValueError, match="used by this pyX2Cscope"):
        remote.update(port=remote.main_port)
    app = create_app(core, static_dir=tmp_path / "nostatic", remote=remote)
    with TestClient(app, base_url="http://localhost"):
        status = remote.update(enabled=True, port=port)
        try:
            assert status["running"] and status["urls"]
            r = httpx.get(f"http://127.0.0.1:{port}/api/remote", timeout=5)
            assert r.status_code == HTTP_OK
        finally:
            status = remote.update(enabled=False)
        assert not status["running"]
    reloaded = RemoteAccess(remote.folder, remote.credentials)
    assert reloaded.port == port and reloaded.enabled is False


def test_external_access_needs_a_password(tmp_path):
    """Without a password external access cannot be enabled, and removing it disables the access."""
    credentials = auth.Credentials(str(tmp_path))
    remote = RemoteAccess(str(tmp_path), credentials)
    with pytest.raises(ValueError, match="password"):
        remote.update(enabled=True)
    credentials.set_password(PASSWORD)
    remote.enabled = True
    credentials.clear_password()
    assert remote.password_changed()["enabled"] is False


SESSION_HOURS = 2.0
SECONDS_PER_HOUR = 3600


def test_sign_in_expires(core, tmp_path, remote, monkeypatch):
    """The cookie lasts the configured sign-in duration; afterwards the password is asked again."""
    remote.credentials.set_session_hours(SESSION_HOURS)
    now = [1_000_000.0]
    monkeypatch.setattr(auth.time, "time", lambda: now[0])
    with client_for(core, tmp_path, remote, REMOTE) as c:
        ok = c.post("/login", data={"name": NAME, "password": PASSWORD})
        assert f"Max-Age={int(SESSION_HOURS * SECONDS_PER_HOUR)}" in ok.headers["set-cookie"]
        assert c.get("/api/status").status_code == HTTP_OK
        now[0] += SESSION_HOURS * SECONDS_PER_HOUR + 1
        assert c.get("/api/status").status_code == HTTP_UNAUTHORIZED


def test_session_hours_limits(remote):
    """The sign-in duration is checked and kept."""
    with pytest.raises(ValueError):
        remote.credentials.set_session_hours(0)
    remote.credentials.set_session_hours(SESSION_HOURS)
    assert auth.Credentials(remote.credentials.folder).session_hours == SESSION_HOURS


def test_sign_out_all_and_device_count(core, tmp_path, remote):
    """Signed-in devices are counted; "sign out all" ends their sign-in, the password stays."""
    with client_for(core, tmp_path, remote, REMOTE) as c, client_for(core, tmp_path, remote, LOCAL) as local:
        assert local.get("/api/remote").json()["clients"] == []
        c.post("/login", data={"name": NAME, "password": PASSWORD})
        assert c.get("/api/status").status_code == HTTP_OK
        clients = local.get("/api/remote").json()["clients"]
        assert [x["address"] for x in clients] == [REMOTE[0]]
        assert c.put("/api/remote/session", json={"hours": 1}).status_code == HTTP_FORBIDDEN   # local only
        assert local.post("/api/remote/signout").json()["clients"] == []
        assert c.get("/api/status").status_code == HTTP_UNAUTHORIZED
        assert remote.credentials.password_set


def test_sign_out_removes_the_device(core, tmp_path, remote):
    """/logout ends the cookie on the device and removes it from the count."""
    with client_for(core, tmp_path, remote, REMOTE) as c:
        c.post("/login", data={"name": NAME, "password": PASSWORD})
        c.get("/api/status")
        assert remote.clients.active()
        c.get("/logout")
        assert not remote.clients.active()


def test_sign_in_needs_a_name_and_shows_it(core, tmp_path, remote):
    """The sign-in page asks for a name; the device list shows it next to the address."""
    with client_for(core, tmp_path, remote, REMOTE) as c, client_for(core, tmp_path, remote, LOCAL) as local:
        assert 'name="name"' in c.get("/").text
        missing = c.post("/login", data={"name": "  ", "password": PASSWORD})
        assert missing.status_code == HTTP_UNAUTHORIZED and "Please enter your name" in missing.text
        c.post("/login", data={"name": "  Anna\n (lab PC) ", "password": PASSWORD})
        assert c.get("/api/status").status_code == HTTP_OK
        [client] = local.get("/api/remote").json()["clients"]
        assert (client["name"], client["address"]) == (NAME, REMOTE[0])
        assert client["id"]
        wrong = c.post("/login", data={"name": "<b>Bob</b>", "password": "nope"})
        assert "&lt;b&gt;Bob&lt;/b&gt;" in wrong.text and "<b>Bob</b>" not in wrong.text   # kept, escaped


def test_name_cannot_be_changed_in_the_cookie(remote):
    """The name is signed: a cookie with another name is no sign-in."""
    cookie, _ = remote.credentials.new_session(NAME)
    assert remote.credentials.session_info(cookie)["name"] == NAME
    sid, expires, _name, signature = cookie.split(".")
    forged = ".".join([sid, expires, auth._encode_name("Admin"), signature])  # noqa: SLF001
    assert remote.credentials.session_info(forged) is None
    assert auth.clean_name("x" * 100) == "x" * auth.MAX_NAME_LENGTH


def test_sign_out_one_device(core, tmp_path, remote):
    """One device can be signed out; the others stay signed in, also after a restart of pyX2Cscope."""
    other = ("192.168.1.21", 50000)
    with client_for(core, tmp_path, remote, REMOTE) as anna, client_for(core, tmp_path, remote, other) as bob, \
            client_for(core, tmp_path, remote, LOCAL) as local:
        anna.post("/login", data={"name": "Anna", "password": PASSWORD})
        bob.post("/login", data={"name": "Bob", "password": PASSWORD})
        anna.get("/api/status")
        bob.get("/api/status")
        clients = {c["name"]: c["id"] for c in local.get("/api/remote").json()["clients"]}
        assert anna.post("/api/remote/signout", json={"id": clients["Bob"]}).status_code == HTTP_FORBIDDEN
        left = local.post("/api/remote/signout", json={"id": clients["Bob"]}).json()["clients"]
        assert [c["name"] for c in left] == ["Anna"]
        assert bob.get("/api/status").status_code == HTTP_UNAUTHORIZED
        assert anna.get("/api/status").status_code == HTTP_OK
        # the live connection of the signed-out device closes afterwards: it must not come back in the list
        bob_session = {"id": clients["Bob"], "expires": 2_000_000_000, "name": "Bob"}
        remote.clients.socket(bob_session, other[0], "", -1)
        assert [c["name"] for c in remote.clients.active()] == ["Anna"]
        restarted = auth.Credentials(remote.credentials.folder)
        assert restarted.session_info(bob.cookies[auth.COOKIE_NAME]) is None
        assert restarted.session_info(anna.cookies[auth.COOKIE_NAME]) is not None


def test_home_folder_is_not_shared_by_default(tmp_path, monkeypatch):
    """Without --root only the working folder is shared, not the home folder with every personal file."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    files = FileAccess(desktop=False, config_folder=str(tmp_path / "config"))
    assert files.roots == [work.resolve()]
    monkeypatch.setattr("pyx2cscope.app.files.request_is_local", lambda: False)    # another computer
    assert not files.allowed(str(tmp_path / "other.elf"))
    monkeypatch.setattr("pyx2cscope.app.files.request_is_local", lambda: True)     # this computer
    assert files.allowed(str(tmp_path / "other.elf"))


def test_shared_folders_of_settings_and_files_in_use(core, tmp_path, remote):
    """Folders of Settings are kept for the next start, the folders of files in use are shared too.

    Only this computer changes them, and a whole drive is refused.
    """
    bench, firmware = tmp_path / "bench", tmp_path / "fw" / "out"
    bench.mkdir()
    firmware.mkdir(parents=True)
    core.files.base = []                               # nothing shared from the start for this test
    with client_for(core, tmp_path, remote, REMOTE) as c, client_for(core, tmp_path, remote, LOCAL) as local:
        c.post("/login", data={"name": NAME, "password": PASSWORD})
        assert c.put("/api/files/shared", json={"folders": [str(bench)]}).status_code == HTTP_FORBIDDEN
        drive = os.path.abspath(os.sep)
        assert local.put("/api/files/shared", json={"folders": [drive]}).status_code == HTTP_BAD_REQUEST
        folders = local.put("/api/files/shared", json={"folders": [str(bench)]}).json()["folders"]
        assert folders == [{"path": str(bench.resolve()), "source": "settings"}]
        assert c.get("/api/files", params={"path": str(bench)}).status_code == HTTP_OK
        assert c.get("/api/files", params={"path": str(firmware)}).status_code == HTTP_FORBIDDEN
        core.script_path = str(firmware / "test.py")    # a file in use: its folder is shared
        assert c.get("/api/files", params={"path": str(firmware)}).status_code == HTTP_OK
    restarted = FileAccess(desktop=False, roots=[str(tmp_path / "work")], config_folder=str(tmp_path / "config"))
    assert bench.resolve() in restarted.roots
