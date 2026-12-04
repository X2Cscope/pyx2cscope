"""Start the application: desktop window (pywebview) or server for browsers (uvicorn)."""

import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from typing import Any, Dict, List, Optional, Sequence

from pyx2cscope.app import missing_packages

DESKTOP_HOST = "127.0.0.1"
# Fixed port of the desktop window: the browser storage (theme, view, layout) belongs to the origin, so a new
# port on every start would forget it. A random port is used only if this one is taken (a second window).
DESKTOP_PORT = 47811
WEBVIEW_STORAGE = "webview"
SERVER_START_TIMEOUT_S = 15.0
REMOTE_PROBE_TIMEOUT_S = 3.0
MAX_TCP_PORT = 65536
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


def _free_port(host: str, preferred: int = 0) -> int:
    """Return ``preferred`` if it is free on ``host``, else a free port chosen by the system."""
    for port in (preferred, 0) if preferred else (0,):
        with socket.socket() as s:
            try:
                s.bind((host, port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise OSError(f"no free port on {host}")


def _startup_actions(core, elf: Optional[str], port: Optional[str], session: Optional[str],
                     dashboard_file: Optional[str] = None):
    """Open the session or connect as given on the command line (errors are logged, the app still starts)."""
    for path in (session, elf, dashboard_file):
        if path:
            core.files.share_folder_of(path)
    if dashboard_file:
        try:
            # -e/--session decide the connection; otherwise the dashboard file's connection is used
            core.open_dashboard(dashboard_file, connect=not (session or elf), use_connection=not (session or elf))
        except Exception:  # noqa: BLE001 - shown in the GUI as an empty dashboard
            logging.exception("could not open the dashboard file %s", dashboard_file)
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
               open_browser: bool = False, dashboard: bool = False, dashboard_file: Optional[str] = None):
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
        dashboard_file: Dashboard file to load at start (connects with its connection without elf/session).
    """
    require(desktop=False)
    import uvicorn

    from pyx2cscope.app.auth import host_is_loopback
    from pyx2cscope.app.server import create_app

    core = _make_core(False, roots)
    remote = _remote(host, port)
    # the last session is restored when the server starts, after the startup actions: not with a dashboard file
    app = create_app(core, restore_last=not (session or elf or dashboard_file), remote=remote)
    _startup_actions(core, elf, serial_port, session, dashboard_file)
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
                dashboard: bool = False, debug: bool = False, dashboard_file: Optional[str] = None):
    """Open the desktop window; the backend runs on a local port until the window closes.

    Args:
        elf: Variable file to load at start.
        serial_port: Serial port to connect at start (with ``elf``).
        session: Session file to open (and connect) at start.
        dashboard: Open only the dashboard window.
        debug: Enable the web inspector of the window.
        dashboard_file: Dashboard file to load at start (connects with its connection without elf/session).
    """
    require(desktop=True)
    import uvicorn
    import webview

    from pyx2cscope.app.server import create_app

    logging.getLogger("asyncio").addFilter(_ConnectionResetFilter())
    core = _make_core(True, None)
    port = _free_port(DESKTOP_HOST, DESKTOP_PORT)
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
    _startup_actions(core, elf, serial_port, session, dashboard_file)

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
    from pyx2cscope.app.sessions import config_dir

    storage = os.path.join(config_dir(), WEBVIEW_STORAGE)
    try:
        # not private: keep the browser storage of the window (theme, last view, layout) between starts
        webview.start(debug=debug, private_mode=False, storage_path=storage)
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

    def open_remote(self, host: str, port: int):
        """Open the pyX2Cscope running on another computer in a new window.

        Args:
            host: IP address or host name of that computer.
            port: Its port (5000 by default, as in ``pyx2cscope -w``).

        Returns:
            dict: ``{"ok": True, "url": ...}`` or ``{"ok": False, "error": ...}`` if it does not answer.
        """
        import urllib.error
        import urllib.request

        import webview

        host = str(host or "").strip()
        try:
            port = int(port)
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid port"}
        if not host or any(c in host for c in "/?#@ ") or not 0 < port < MAX_TCP_PORT:
            return {"ok": False, "error": "enter an IP address or host name and a port"}
        base = f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
        try:
            urllib.request.urlopen(f"{base}/api/info", timeout=REMOTE_PROBE_TIMEOUT_S).close()
        except urllib.error.HTTPError:
            pass                      # it answers (e.g. 401 before signing in)
        except (OSError, ValueError) as e:
            return {"ok": False, "error": f"{host}:{port} does not answer ({getattr(e, 'reason', e)})"}
        webview.create_window(f"pyX2Cscope – {host}:{port}", f"{base}/", width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
                              min_size=MIN_WINDOW_SIZE)
        return {"ok": True, "url": f"{base}/"}

    def open_url(self, url: str):
        """Open a web page (documentation, GitHub) in the system browser; only http(s) addresses."""
        if not isinstance(url, str) or not url.lower().startswith(("https://", "http://")):
            return False
        return webbrowser.open(url)
