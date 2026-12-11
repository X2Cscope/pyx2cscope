"""Native file dialogs of the desktop windows: each window shows its own, so it stays in front."""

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
