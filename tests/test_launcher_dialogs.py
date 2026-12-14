"""Native file dialogs of the desktop windows: each window shows its own, so it stays in front."""

import logging
import sys

import pytest

webview = pytest.importorskip("webview")

from pyx2cscope.app import launcher  # noqa: E402
from pyx2cscope.app.files import FILE_KINDS  # noqa: E402

CHOSEN = r"C:\work\motor.x2cd.json"


class FakeWindow:
    """Records the dialogs shown on it."""

    def __init__(self, result=None):
        """Answer every dialog with ``result``."""
        self.result = result
        self.calls = []

    def create_file_dialog(self, dialog_type, **kwargs):
        """Fake of pywebview's create_file_dialog."""
        self.calls.append((dialog_type, kwargs))
        return self.result


def test_dashboard_window_shows_its_own_dialog():
    """The dashboard window's dialog belongs to it, not to the main window."""
    main, dashboard = FakeWindow(), FakeWindow((CHOSEN,))
    api = launcher._DashboardWindowApi()
    api._window = dashboard
    launcher._native_dialog([main])        # the server's dialog stays on the main window
    assert api.choose_file("save", "dashboard", r"C:\work", "motor.x2cd.json") == CHOSEN
    assert main.calls == []
    dialog_type, kwargs = dashboard.calls[0]
    assert dialog_type == webview.FileDialog.SAVE
    assert kwargs == {"directory": r"C:\work", "file_types": tuple(FILE_KINDS["dashboard"]),
                      "save_filename": "motor.x2cd.json"}


def test_main_window_dialog_and_cancel():
    """The main window has its own dialog too; cancelling returns None, unknown modes show nothing."""
    window = FakeWindow(None)
    api = launcher._WindowApi("http://127.0.0.1:1")
    api._window = window
    assert api.choose_file("open", "elf") is None
    assert window.calls[0][0] == webview.FileDialog.OPEN
    assert api.choose_file("delete", "elf") is None and len(window.calls) == 1
    assert launcher._DashboardWindowApi().choose_file("open", "any") is None   # no window yet


def test_window_backend_problem_when_dotnet_does_not_load(monkeypatch):
    """Without .NET (pythonnet) the window cannot open: the reason is returned, so the browser is used instead."""
    monkeypatch.setattr(launcher.os, "name", "nt")
    monkeypatch.setitem(sys.modules, "clr", None)          # import clr raises ImportError
    assert "NET" in launcher.window_backend_problem()
    monkeypatch.setattr(launcher.os, "name", "posix")
    assert launcher.window_backend_problem() is None


def test_websockets_is_an_app_requirement():
    """The app requires a WebSocket library: uvicorn serves no WebSocket (the live connection) without a WebSocket library."""
    from pyx2cscope.app import APP_REQUIREMENTS

    assert "websockets" in APP_REQUIREMENTS


def test_harmless_shutdown_message_is_hidden():
    """The timeout message of uvicorn without cancelled requests is hidden; one that cancelled requests stays."""
    def record(text):
        return logging.LogRecord("uvicorn.error", logging.ERROR, __file__, 1, text, None, None)

    hide = launcher._NothingCancelledFilter()  # noqa: SLF001
    assert not hide.filter(record("Cancel 0 running task(s), timeout graceful shutdown exceeded"))
    assert hide.filter(record("Cancel 2 running task(s), timeout graceful shutdown exceeded"))
    assert hide.filter(record("something else"))
