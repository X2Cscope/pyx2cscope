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


def run_server(host: str = "localhost", port: int = 5000, roots: Optional[Sequence[str]] = None,
               elf: Optional[str] = None, serial_port: Optional[str] = None, session: Optional[str] = None,
               open_browser: bool = False, dashboard: bool = False, token: Optional[str] = None):
    """Serve the application to browsers until Ctrl+C.

    Args:
        host: Address to listen on; ``0.0.0.0`` accepts other devices, which need the access token.
        port: TCP port.
        roots: Folders the file browser shares (default: home and working folder).
        elf: Variable file to load at start.
        serial_port: Serial port to connect at start (with ``elf``).
        session: Session file to open (and connect) at start.
        open_browser: Open the default browser.
        dashboard: Open the dashboard instead of the main page in the browser.
        token: Access token for other devices (default: environment variable or the stored token).
    """
    require(desktop=False)
    import uvicorn

    from pyx2cscope.app import auth
    from pyx2cscope.app.server import create_app
    from pyx2cscope.app.sessions import config_dir

    loopback_only = auth.host_is_loopback(host)
    access_token = None
    path = "/dashboard" if dashboard else "/"
    if not loopback_only:
        try:
            access_token, source = auth.load_or_create_token(config_dir(), token)
        except ValueError as e:
            raise SystemExit(f"pyX2Cscope: {e}") from e
    core = _make_core(False, roots)
    app = create_app(core, restore_last=not session and not elf, token=access_token, loopback_only=loopback_only)
    _startup_actions(core, elf, serial_port, session)
    local = "localhost" if not loopback_only else host
    url = f"http://{local}:{port}{path}"
    print(f"pyX2Cscope app: {url}  (API documentation: http://{local}:{port}/docs)")
    if access_token:
        where = {"option": "--token", "environment": auth.TOKEN_ENV,
                 "file": auth.config_token_file(config_dir()), "new": auth.config_token_file(config_dir())}[source]
        print(f"Other devices need the access token ({where}):\n  {access_token}")
        for address in auth.access_urls(host, port, access_token, path):
            print(f"  {address}")
        print("Anyone with the token can write target variables and run Python scripts on this computer.")
    sys.stdout.flush()   # stdout of a service is a pipe (journal): show the token right away
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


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
    app = create_app(core, restore_last=not session and not elf)
    port = _free_port(DESKTOP_HOST)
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
