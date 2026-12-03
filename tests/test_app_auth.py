"""Tests of the access control of the app server (pyx2cscope.app.auth): token, cookie, origin, host."""

import os

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from pyx2cscope.app import auth  # noqa: E402
from pyx2cscope.app.core import AppCore  # noqa: E402
from pyx2cscope.app.server import create_app  # noqa: E402
from tests.utils.fake_x2cscope import FakeX2CScope  # noqa: E402

TOKEN = "s3cret-token"
HTTP_OK = 200
HTTP_SEE_OTHER = 303
HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
REMOTE = ("192.168.1.20", 50000)
LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def core(tmp_path):
    """A backend with a fake target."""
    core = AppCore(roots=[str(tmp_path)], config_folder=str(tmp_path / "config"),
                   scope_factory=lambda **kw: FakeX2CScope(**kw))
    yield core
    core.shutdown()


def client_for(core, tmp_path, client, token=TOKEN, loopback_only=False, base_url="http://testserver"):
    """Return a test client that connects from the given address."""
    app = create_app(core, static_dir=tmp_path / "nostatic", token=token, loopback_only=loopback_only)
    app.user_middleware[0].kwargs["sleep"] = lambda _s: None   # no delay after wrong tokens
    return TestClient(app, client=client, base_url=base_url, follow_redirects=False)


def test_remote_client_needs_the_token(core, tmp_path):
    """Other computers get 401 for the API and the login page for pages."""
    with client_for(core, tmp_path, REMOTE) as c:
        assert c.get("/api/status").status_code == HTTP_UNAUTHORIZED
        page = c.get("/")
        assert page.status_code == HTTP_UNAUTHORIZED and "Access token" in page.text
        assert c.get("/openapi.json").status_code == HTTP_UNAUTHORIZED
        assert c.get("/favicon.svg").status_code != HTTP_UNAUTHORIZED     # public


def test_token_in_the_address_sets_a_cookie(core, tmp_path):
    """/?token=... redirects to the page without the token and sets an HttpOnly cookie."""
    with client_for(core, tmp_path, REMOTE) as c:
        r = c.get(f"/dashboard?token={TOKEN}&x=1")
        assert r.status_code == HTTP_SEE_OTHER and r.headers["location"] == "/dashboard?x=1"
        cookie = r.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
        assert c.get("/api/status").status_code == HTTP_OK                # the client keeps the cookie


def test_login_form(core, tmp_path):
    """The login page accepts the right token only and returns to the requested page."""
    with client_for(core, tmp_path, REMOTE) as c:
        wrong = c.post("/login", data={"token": "nope", "next": "/"})
        assert wrong.status_code == HTTP_UNAUTHORIZED and "Wrong access token" in wrong.text
        ok = c.post("/login", data={"token": TOKEN, "next": "/dashboard"})
        assert ok.status_code == HTTP_SEE_OTHER and ok.headers["location"] == "/dashboard"
        evil = c.post("/login", data={"token": TOKEN, "next": "//evil.example"})
        assert evil.headers["location"] == "/"


def test_bearer_token_for_programs(core, tmp_path):
    """Programs send the token in the Authorization header."""
    with client_for(core, tmp_path, REMOTE) as c:
        assert c.get("/?token=wrong").status_code == HTTP_UNAUTHORIZED
        assert c.get("/api/status", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == HTTP_OK
        assert c.get("/api/status", headers={"Authorization": "Bearer x"}).status_code == HTTP_UNAUTHORIZED


def test_websocket_needs_the_token(core, tmp_path):
    """The WebSocket of other computers is closed without the token."""
    with client_for(core, tmp_path, REMOTE) as c:
        with pytest.raises(Exception), c.websocket_connect("/ws") as ws:  # noqa: B017, PT011
            ws.receive_text()
        with c.websocket_connect("/ws", headers={"Authorization": f"Bearer {TOKEN}"}) as ws:
            assert ws.receive_json()["topic"]


def test_local_clients_need_no_token(core, tmp_path):
    """Clients on this computer (desktop window, local browser, kiosk) need no token."""
    with client_for(core, tmp_path, LOCAL) as c:
        assert c.get("/api/status").status_code == HTTP_OK


def test_other_web_sites_are_refused(core, tmp_path):
    """Changes and WebSockets from pages of other origins are refused, also locally."""
    with client_for(core, tmp_path, LOCAL, token=None, loopback_only=True, base_url="http://localhost:5000") as c:
        evil = {"Origin": "http://evil.example"}
        assert c.post("/api/disconnect", headers=evil).status_code == HTTP_FORBIDDEN
        assert c.post("/api/disconnect", headers={"Origin": "http://localhost:5000"}).status_code == HTTP_OK
        assert c.get("/api/status", headers=evil).status_code == HTTP_OK     # reads are same-origin in browsers
        with pytest.raises(Exception), c.websocket_connect("/ws", headers=evil) as ws:  # noqa: B017, PT011
            ws.receive_text()


def test_loopback_server_checks_the_host_name(core, tmp_path):
    """DNS rebinding: a loopback-only server answers only to loopback host names."""
    with client_for(core, tmp_path, LOCAL, token=None, loopback_only=True, base_url="http://attacker.example") as c:
        assert c.get("/api/status").status_code == HTTP_FORBIDDEN
    with client_for(core, tmp_path, LOCAL, token=None, loopback_only=True, base_url="http://127.0.0.1:5000") as c:
        assert c.get("/api/status").status_code == HTTP_OK


def test_network_server_needs_a_token(core, tmp_path):
    """A server reachable from other computers cannot be created without a token."""
    app = create_app(core, static_dir=tmp_path, token=None, loopback_only=False)
    with pytest.raises(ValueError, match="access token"), TestClient(app):
        pass


def test_token_sources(tmp_path, monkeypatch):
    """Option, environment variable, stored file; a new token is stored and kept."""
    monkeypatch.delenv(auth.TOKEN_ENV, raising=False)
    token, source = auth.load_or_create_token(str(tmp_path))
    assert source == "new" and len(token) >= auth.TOKEN_BYTES
    assert auth.load_or_create_token(str(tmp_path)) == (token, "file")
    monkeypatch.setenv(auth.TOKEN_ENV, "from-env")
    assert auth.load_or_create_token(str(tmp_path)) == ("from-env", "environment")
    assert auth.load_or_create_token(str(tmp_path), " given ") == ("given", "option")
    with pytest.raises(ValueError, match="empty"):
        auth.load_or_create_token(str(tmp_path), " ")
    assert os.path.isfile(auth.config_token_file(str(tmp_path)))


def test_loopback_detection():
    """Loopback addresses and host names."""
    assert auth.is_loopback("127.0.0.1") and auth.is_loopback("::1") and auth.is_loopback("::ffff:127.0.0.1")
    assert not auth.is_loopback("192.168.0.5") and not auth.is_loopback(None)
    assert auth.host_is_loopback("localhost") and not auth.host_is_loopback("0.0.0.0")


def test_access_urls_contain_the_token():
    """The printed addresses carry the token."""
    urls = auth.access_urls("10.0.0.7", 5000, "a b", "/dashboard")
    assert urls == ["http://10.0.0.7:5000/dashboard?token=a%20b"]
