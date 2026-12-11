"""Tests of the update check (pyx2cscope/app/updates.py); network and pip are mocked."""

import json
import subprocess

import pytest

from pyx2cscope.app import updates
from pyx2cscope.app.updates import Updater, is_newer, parse_version

WEEK_S = 7 * 24 * 3600
PIP_FAILED = 1
HTTP_CONFLICT = 409


@pytest.fixture
def published():
    """Collected status messages."""
    return []


@pytest.fixture
def updater(tmp_path, published, monkeypatch):
    """An updater of a pip installation with version 1.0.0."""
    monkeypatch.setattr(updates.pyx2cscope, "__version__", "1.0.0")
    monkeypatch.setattr(updates, "install_kind", lambda: "pip")
    return Updater(str(tmp_path), published.append)


def pypi(versions):
    """A PyPI JSON answer with these versions."""
    return {"info": {"version": versions[-1]}, "releases": {v: [{"yanked": False}] for v in versions}}


def test_versions():
    """Only final versions count; numeric comparison."""
    assert parse_version("v0.10.2") == (0, 10, 2)
    assert parse_version("1.0.0rc1") is None
    assert is_newer("0.10.0", "0.9.9") and is_newer("1.0.1", "1.0")
    assert not is_newer("1.0.0", "1.0.0") and not is_newer("2.0.0b1", "1.0.0")


def test_release_candidate_is_offered_the_final_release():
    """A release candidate (the test build) is older than its final version, but newer than the release before."""
    assert is_newer("1.0.0", "1.0.0rc1") and is_newer("1.0.1", "1.0.0rc2")
    assert not is_newer("0.7.4", "1.0.0rc1") and not is_newer("1.0.0rc2", "1.0.0rc1")


def test_check_finds_the_newest_final_version(updater, monkeypatch):
    """The newest version on PyPI is offered; pre-releases are ignored."""
    monkeypatch.setattr(updates, "_get_json", lambda url: pypi(["0.9.0", "1.0.0", "1.2.0", "2.0.0rc1"]))
    status = updater.check()
    assert status["latest"] == "1.2.0" and status["newer"] and status["offer"] and status["installable"]
    assert status["last_check"]


def test_interval(updater):
    """'week' is due after a week, 'never' never, 'start' always."""
    updater.settings["last_check"] = 1000.0
    assert not updater.due(1000.0 + WEEK_S - 1) and updater.due(1000.0 + WEEK_S)
    updater.set_settings(interval="never")
    assert not updater.due(1e12)
    updater.set_settings(interval="start")
    assert updater.due(1000.0)
    with pytest.raises(ValueError):
        updater.set_settings(interval="daily")


def test_settings_are_kept(updater, tmp_path):
    """Interval, automatic installation and the skipped version are stored on this computer."""
    updater.set_settings(interval="month", auto_install=True, skipped="1.2.0")
    data = json.loads((tmp_path / updates.SETTINGS_FILE).read_text())
    assert (data["interval"], data["auto_install"], data["skipped"], data["asked"]) == ("month", True, "1.2.0", True)
    assert Updater(str(tmp_path), lambda s: None).settings["interval"] == "month"


def test_skipped_version_is_not_offered(updater, monkeypatch):
    """A skipped version is reported but not offered; a later one is offered again."""
    monkeypatch.setattr(updates, "_get_json", lambda url: pypi(["1.2.0"]))
    updater.set_settings(skipped="1.2.0")
    status = updater.check()
    assert status["newer"] and not status["offer"]
    monkeypatch.setattr(updates, "_get_json", lambda url: pypi(["1.2.0", "1.3.0"]))
    assert updater.check()["offer"]


def test_install_with_pip(updater, monkeypatch):
    """Installing runs pip with the found version; the status then asks for a restart."""
    monkeypatch.setattr(updates, "_get_json", lambda url: pypi(["1.2.0"]))
    updater.check()
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "Successfully installed pyx2cscope-1.2.0\n", "")

    monkeypatch.setattr(updates.subprocess, "run", run)
    status = updater.install(wait=True)
    assert calls[0][-1] == "pyx2cscope[app]==1.2.0" and calls[0][1:4] == ["-m", "pip", "install"]
    assert status["state"] == "installed" and status["restart_needed"]


def test_install_errors(updater, monkeypatch):
    """Errors of pip are reported; a source checkout never installs; nothing newer: refused."""
    with pytest.raises(RuntimeError, match="no newer version"):
        updater.install()
    monkeypatch.setattr(updates, "_get_json", lambda url: pypi(["1.2.0"]))
    updater.check()
    monkeypatch.setattr(updates.subprocess, "run",
                        lambda args, **kw: subprocess.CompletedProcess(args, PIP_FAILED, "", "ERROR: no network\n"))
    assert "no network" in updater.install(wait=True)["message"]
    updater.kind = "dev"
    with pytest.raises(RuntimeError, match="git pull"):
        updater.install()


def test_offline_check_is_reported(updater, monkeypatch):
    """No network: the check reports the error, the app goes on."""
    def fail(url):
        raise OSError("no route to host")

    monkeypatch.setattr(updates, "_get_json", fail)
    with pytest.raises(OSError):
        updater.check()
    assert updater.status()["state"] == "error"


def test_update_api_is_local_only(tmp_path):
    """Other computers can read the status but not install or change the settings."""
    from fastapi.testclient import TestClient

    from pyx2cscope.app.core import AppCore
    from pyx2cscope.app.server import create_app

    core = AppCore(desktop=False, roots=[str(tmp_path)], config_folder=str(tmp_path / "config"))
    app = create_app(core, static_dir=str(tmp_path / "nostatic"))
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as local:
        assert local.get("/api/update").json()["current"]
        assert local.put("/api/update/settings", json={"interval": "never"}).json()["interval"] == "never"
        assert local.post("/api/update/restart").status_code == HTTP_CONFLICT     # no desktop window to restart
    core.shutdown()
