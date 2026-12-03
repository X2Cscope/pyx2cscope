"""Start the application: desktop window (pywebview) or server for browsers (uvicorn)."""

import logging
import socket
import sys
import threading
import time
import webbrowser
from typing import Any, Dict, List, Optional, Sequence

from pyx2cscope.app import missing_packages

DESKTOP_HOST = "127.0.0.1"
SERVER_START_TIMEOUT_S = 15.0
WINDOW_SIZE = (1400, 900)
DASHBOARD_WINDOW_SIZE = (1100, 800)
MIN_WINDOW_SIZE = (900, 600)


def require(desktop: bool):
    """Stop with an install hint if packages of the application are missing.

    Args:
        desktop: Also require the desktop window (pywebview).

    Raises:
        SystemExit: If a package is missing.
    """
    missing = missing_packages(desktop)
    if missing:
        names = ", ".join("pywebview" if m == "webview" else m for m in missing)
        raise SystemExit(f"The pyX2Cscope app needs {names}, which is not installed.\n"
                         'Install it with:  pip install "pyx2cscope[app]"')


class _ConnectionResetFilter(logging.Filter):
    """Hide the asyncio error logged on Windows when the window closes its connections abruptly."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        return not isinstance(exc, ConnectionResetError)


def _free_port(host: str) -> int:
    with socket.socket() as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def _startup_actions(core, elf: Optional[str], port: Optional[str], session: Optional[str]):
    """Open the session or connect as given on the command line (errors are logged, the app still starts)."""
    for path in (session, elf):
        if path:
            core.files.share_folder_of(path)
    try:
        if session:
            core.open_session(session, connect=True)
        elif elf:
            params: Dict[str, Any] = core.device.params.to_dict()
            params["elf_file"] = elf
            if port:
                params.update(interface="serial", port=port)
            core.device.params = type(core.device.params).from_dict(params)
            if port:
                core.connect(params)
    except Exception:  # noqa: BLE001 - shown in the GUI as not connected
        logging.exception("startup connection failed")


def _make_core(desktop: bool, roots: Optional[Sequence[str]]):
    from pyx2cscope.app.core import AppCore

    return AppCore(desktop=desktop, roots=roots)


def _remote(main_host: str, main_port: int):
    from pyx2cscope.app.auth import Credentials
    from pyx2cscope.app.remote import RemoteAccess
    from pyx2cscope.app.sessions import config_dir

    folder = config_dir()
    return RemoteAccess(folder, Credentials(folder), main_host=main_host, main_port=main_port)


def _print_external(remote):
    status = remote.status()
    if not status["urls"]:
        return
    print("Other computers: " + ", ".join(status["urls"]))
    if not status["password_set"]:
        print("  No password is set, so they are refused. Set one in the Settings view on this computer "
              "or with: pyx2cscope --set-password")
    else:
        print("  They sign in with the password of the Settings view. Anyone with it can write target "
              "variables and run Python scripts on this computer.")


def run_server(host: str = "localhost", port: int = 5000, roots: Optional[Sequence[str]] = None,
               elf: Optional[str] = None, serial_port: Optional[str] = None, session: Optional[str] = None,
               open_browser: bool = False, dashboard: bool = False):
    """Serve the application to browsers until Ctrl+C.

    Args:
        host: Address to listen on; ``0.0.0.0`` accepts other computers, which sign in with the password.
        port: TCP port.
        roots: Folders the file browser shares (default: home and working folder).
        elf: Variable file to load at start.
        serial_port: Serial port to connect at start (with ``elf``).
        session: Session file to open (and connect) at start.
        open_browser: Open the default browser.
        dashboard: Open the dashboard instead of the main page in the browser.
    """
    require(desktop=False)
    import uvicorn

    from pyx2cscope.app.auth import host_is_loopback
    from pyx2cscope.app.server import create_app

    core = _make_core(False, roots)
    remote = _remote(host, port)
    app = create_app(core, restore_last=not session and not elf, remote=remote)
    _startup_actions(core, elf, serial_port, session)
    local = host if host_is_loopback(host) else "localhost"
    url = f"http://{local}:{port}{'/dashboard' if dashboard else '/'}"
    print(f"pyX2Cscope app: {url}  (API documentation: http://{local}:{port}/docs)")
    _print_external(remote)
    sys.stdout.flush()   # stdout of a service is a pipe (journal)
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


def set_password_interactive() -> int:
    """Ask for the password of other computers twice and store it (``pyx2cscope --set-password``).

    Returns:
        int: The exit code (0 if stored).
    """
    import getpass

    from pyx2cscope.app.auth import Credentials
    from pyx2cscope.app.sessions import config_dir

    credentials = Credentials(config_dir())
    try:
        first = getpass.getpass("New password for other computers: ")
        if first != getpass.getpass("Repeat the password: "):
            print("The passwords differ, nothing changed.")
            return 1
        credentials.set_password(first)
    except ValueError as e:
        print(f"Not changed: {e}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nNothing changed.")
        return 1
    print(f"Password stored in {credentials.path}. Signed-in devices must sign in again (restart pyX2Cscope).")
    return 0


def _native_dialog(window_ref: List[Any]):
    import webview

    def dialog(mode: str, file_types: Sequence[str], directory: Optional[str], filename: Optional[str]):
        window = window_ref[0]
        dialog_type = webview.FileDialog.SAVE if mode == "save" else webview.FileDialog.OPEN
        if mode == "folder":
            dialog_type = webview.FileDialog.FOLDER
        kwargs = {"directory": directory or "", "file_types": tuple(file_types)}
        if mode == "save":
            kwargs["save_filename"] = filename or ""
        try:
            result = window.create_file_dialog(dialog_type, **kwargs)
        except Exception:  # noqa: BLE001 - some back-ends reject file types; retry without them
            kwargs.pop("file_types")
            result = window.create_file_dialog(dialog_type, **kwargs)
        if not result:
            return None
        return result if isinstance(result, str) else result[0]

    return dialog


def run_desktop(elf: Optional[str] = None, serial_port: Optional[str] = None, session: Optional[str] = None,
                dashboard: bool = False, debug: bool = False):
    """Open the desktop window; the backend runs on a local port until the window closes.

    Args:
        elf: Variable file to load at start.
        serial_port: Serial port to connect at start (with ``elf``).
        session: Session file to open (and connect) at start.
        dashboard: Open only the dashboard window.
        debug: Enable the web inspector of the window.
    """
    require(desktop=True)
    import uvicorn
    import webview

    from pyx2cscope.app.server import create_app

    logging.getLogger("asyncio").addFilter(_ConnectionResetFilter())
    core = _make_core(True, None)
    port = _free_port(DESKTOP_HOST)
    remote = _remote(DESKTOP_HOST, port)
    app = create_app(core, restore_last=not session and not elf, remote=remote)
    server = uvicorn.Server(uvicorn.Config(app, host=DESKTOP_HOST, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, name="pyx2cscope-server", daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT_S
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise SystemExit("pyX2Cscope: the backend did not start")
    _startup_actions(core, elf, serial_port, session)

    base = f"http://{DESKTOP_HOST}:{port}"
    window_ref: List[Any] = []
    if dashboard:
        window = webview.create_window("pyX2Cscope Dashboard", f"{base}/dashboard", width=DASHBOARD_WINDOW_SIZE[0],
                                       height=DASHBOARD_WINDOW_SIZE[1], min_size=MIN_WINDOW_SIZE)
    else:
        window = webview.create_window("pyX2Cscope", f"{base}/", width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
                                       min_size=MIN_WINDOW_SIZE, js_api=_WindowApi(base))
    window_ref.append(window)
    core.files.dialog = _native_dialog(window_ref)
    try:
        webview.start(debug=debug)
    finally:
        server.should_exit = True
        thread.join(timeout=10)


class _WindowApi:
    """Functions the frontend can call in the desktop window (``window.pywebview.api``)."""

    def __init__(self, base: str):
        self._base = base

    def open_dashboard(self):
        """Open the dashboard in a second window."""
        import webview

        webview.create_window("pyX2Cscope Dashboard", f"{self._base}/dashboard", width=DASHBOARD_WINDOW_SIZE[0],
                              height=DASHBOARD_WINDOW_SIZE[1], min_size=MIN_WINDOW_SIZE)
        return True
