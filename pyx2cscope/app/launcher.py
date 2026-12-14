"""Start the application: desktop window (pywebview) or server for browsers (uvicorn)."""

import logging
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any, Dict, List, Optional, Sequence

import pyx2cscope
from pyx2cscope.app import missing_packages

DESKTOP_HOST = "127.0.0.1"
# Fixed port of the desktop window: the browser storage (theme, view, layout) belongs to the origin, so a new
# port on every start would forget it. A random port is used only if this one is taken (a second window).
DESKTOP_PORT = 47811
WEBVIEW_STORAGE = "webview"
SERVER_START_TIMEOUT_S = 15.0
WINDOW_TITLE = f"pyX2Cscope {pyx2cscope.__version__}"
GRACEFUL_SHUTDOWN_S = 2         # open connections (WebSockets) may delay the web server stop this long
DESKTOP_GRACEFUL_SHUTDOWN_S = 0.5   # the window is closed and the app stopped: nothing to wait for
SHUTDOWN_STEP_S = 5.0           # longest wait for one shutdown step after the window closed
REMOTE_PROBE_TIMEOUT_S = 3.0
MAX_TCP_PORT = 65536
WINDOW_SIZE = (1400, 900)
DASHBOARD_WINDOW_SIZE = (1100, 800)
MIN_WINDOW_SIZE = (900, 600)
_MB_ICONWARNING = 0x30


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


class _NothingCancelledFilter(logging.Filter):
    """Hide uvicorn's "Cancel 0 running task(s), timeout graceful shutdown exceeded" (nothing was cancelled).

    On Windows the sockets of the closed window can take a moment to close; uvicorn then logs this error
    after its graceful timeout although no request is running. Cancelled requests (more than 0) are kept.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.getMessage().startswith("Cancel 0 running task(s)")
                    and "graceful shutdown" in record.getMessage())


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


def _start_demo(core, dashboard_file: Optional[str] = None):
    """Connect to the simulated target and open the demo dashboard (or ``dashboard_file``).

    The demo files are copied to the folder ``demo`` of the user configuration folder first, so the logger
    and the script button write there and the user can change the dashboard.
    """
    from pyx2cscope.app import demo

    demo_dashboard = demo.install_demo(core.recent.folder)
    path = dashboard_file or demo_dashboard
    for shared in (path, demo_dashboard):
        core.files.share_folder_of(shared)
    try:
        core.open_dashboard(path, use_connection=False)
    except Exception:  # noqa: BLE001 - shown in the GUI as an empty dashboard
        logging.exception("could not open the dashboard file %s", path)
    try:
        core.connect(demo.demo_connection(demo_dashboard))
    except Exception:  # noqa: BLE001 - shown in the GUI as not connected
        logging.exception("could not connect to the demo target")
    print(f"pyX2Cscope demo: simulated motor, demo files in {os.path.dirname(demo_dashboard)}")


def _startup_actions(core, elf: Optional[str], port: Optional[str], session: Optional[str],
                     dashboard_file: Optional[str] = None, demo: bool = False):
    """Open the session or connect as given on the command line (errors are logged, the app still starts)."""
    if demo:
        _start_demo(core, dashboard_file)
        return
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


def _make_core(desktop: bool, roots: Optional[Sequence[str]], demo: bool = False):
    from pyx2cscope.app.core import AppCore

    if demo:
        from pyx2cscope.app.demo import DemoTarget

        # every connection goes to the simulated target; the user's last session is kept as it is
        return AppCore(desktop=desktop, roots=roots, scope_factory=DemoTarget, autosave=False)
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
               open_browser: bool = False, dashboard: bool = False, dashboard_file: Optional[str] = None,
               demo: bool = False):
    """Serve the application to browsers until Ctrl+C.

    Args:
        host: Address to listen on; ``0.0.0.0`` accepts other computers, which sign in with the password.
        port: TCP port.
        roots: Folders the file browser shares with other computers (default: the working folder).
        elf: Variable file to load at start.
        serial_port: Serial port to connect at start (with ``elf``).
        session: Session file to open (and connect) at start.
        open_browser: Open the default browser.
        dashboard: Open the dashboard instead of the main page in the browser.
        dashboard_file: Dashboard file to load at start (connects with its connection without elf/session).
        demo: Connect to the simulated target and open the demo dashboard (or ``dashboard_file``).
    """
    require(desktop=False)
    import uvicorn

    from pyx2cscope.app.auth import host_is_loopback
    from pyx2cscope.app.server import create_app

    core = _make_core(False, roots, demo)
    remote = _remote(host, port)
    # the last session is restored when the server starts, after the startup actions: not with a dashboard file
    app = create_app(core, restore_last=not (session or elf or dashboard_file or demo), remote=remote)
    _startup_actions(core, elf, serial_port, session, dashboard_file, demo)
    core.updater.check_at_start()           # in the background, if due (setting of this computer)
    local = host if host_is_loopback(host) else "localhost"
    url = f"http://{local}:{port}{'/dashboard' if dashboard else '/'}"
    print(f"pyX2Cscope app: {url}  (API documentation: http://{local}:{port}/docs)")
    _print_external(remote)
    sys.stdout.flush()   # stdout of a service is a pipe (journal)
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    logging.getLogger("uvicorn.error").addFilter(_NothingCancelledFilter())
    # Ctrl+C: open browsers (WebSockets) may delay the stop GRACEFUL_SHUTDOWN_S
    uvicorn.run(app, host=host, port=port, log_level="warning", timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S)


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


def _show_file_dialog(window, mode: str, file_types: Sequence[str], directory: Optional[str],
                      filename: Optional[str]) -> Optional[str]:
    """Show the native file dialog as a child of ``window``: that window stays in front (not the main window)."""
    import webview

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


def _choose_file(window, mode: str, kind: str, directory: Optional[str], filename: Optional[str]) -> Optional[str]:
    """The native file dialog of one window, called from its page (``window.pywebview.api.choose_file``)."""
    from pyx2cscope.app.files import FILE_KINDS

    if window is None or mode not in ("open", "save", "folder"):
        return None
    return _show_file_dialog(window, mode, FILE_KINDS.get(kind, FILE_KINDS["any"]), directory, filename)


def _native_dialog(window_ref: List[Any]):
    """The file dialog of ``POST /api/files/dialog``: on the main window (pages that cannot call their own)."""

    def dialog(mode: str, file_types: Sequence[str], directory: Optional[str], filename: Optional[str]):
        return _show_file_dialog(window_ref[0], mode, file_types, directory, filename)

    return dialog


def run_desktop(elf: Optional[str] = None, serial_port: Optional[str] = None, session: Optional[str] = None,
                dashboard: bool = False, debug: bool = False, dashboard_file: Optional[str] = None,
                demo: bool = False):
    """Open the desktop window; the backend runs on a local port until the window closes.

    Args:
        elf: Variable file to load at start.
        serial_port: Serial port to connect at start (with ``elf``).
        session: Session file to open (and connect) at start.
        dashboard: Open only the dashboard window.
        debug: Enable the web inspector of the window.
        dashboard_file: Dashboard file to load at start (connects with its connection without elf/session).
        demo: Connect to the simulated target and open the demo dashboard (or ``dashboard_file``).
    """
    require(desktop=True)
    import uvicorn
    import webview

    from pyx2cscope.app.server import create_app

    logging.getLogger("asyncio").addFilter(_ConnectionResetFilter())
    logging.getLogger("uvicorn.error").addFilter(_NothingCancelledFilter())
    _windows_app_id()              # before the first window: the taskbar groups pyX2Cscope apart from Python
    core = _make_core(True, None, demo)
    port = _free_port(DESKTOP_HOST, DESKTOP_PORT)
    remote = _remote(DESKTOP_HOST, port)
    app = create_app(core, restore_last=not (session or elf or demo), remote=remote)
    server = uvicorn.Server(uvicorn.Config(app, host=DESKTOP_HOST, port=port, log_level="warning",
                                           timeout_graceful_shutdown=DESKTOP_GRACEFUL_SHUTDOWN_S))
    thread = threading.Thread(target=server.run, name="pyx2cscope-server", daemon=True)
    thread.start()
    deadline = time.monotonic() + SERVER_START_TIMEOUT_S
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise SystemExit("pyX2Cscope: the backend did not start")
    _startup_actions(core, elf, serial_port, session, dashboard_file, demo)
    core.updater.check_at_start()           # in the background, if due (setting of this computer)
    # restart after an update: close every window; _shutdown_desktop then starts pyX2Cscope again
    core.restart = lambda: [w.destroy() for w in list(webview.windows)]

    base = f"http://{DESKTOP_HOST}:{port}"
    problem = window_backend_problem()
    if problem:
        # without a window the app would end at once without a word: use the browser instead
        try:
            _browser_instead(f"{base}/dashboard" if dashboard else f"{base}/", problem)
        finally:
            _shutdown_desktop(core, remote, server, thread)
        return
    window_ref: List[Any] = []
    if dashboard:
        window = _dashboard_window(base)
    else:
        main_api = _WindowApi(base)
        window = _with_icon(webview.create_window(WINDOW_TITLE, f"{base}/", width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
                                                  min_size=MIN_WINDOW_SIZE, js_api=main_api))
        main_api._window = window
    window_ref.append(window)
    core.files.dialog = _native_dialog(window_ref)
    from pyx2cscope.app.sessions import config_dir

    storage = os.path.join(config_dir(), WEBVIEW_STORAGE)
    try:
        # not private: keep the browser storage of the window (theme, last view, layout) between starts
        icon = ICON_PNG if os.name != "nt" and os.path.isfile(ICON_PNG) else None   # Windows: _with_icon()
        webview.start(debug=debug, private_mode=False, storage_path=storage, icon=icon)
    finally:
        _shutdown_desktop(core, remote, server, thread)


def window_backend_problem() -> Optional[str]:
    """Return why the desktop window cannot open, or None if it can.

    On Windows pywebview needs .NET (pythonnet): if it cannot load, pywebview returns at once without a
    window. A known cause is a copy of the executable that Windows blocks as downloaded from the internet
    (mark of the web), without the ``pyX2Cscope.exe.config`` that the build puts next to the executable.
    """
    if os.name != "nt":
        return None
    try:
        import clr  # noqa: F401 - pythonnet: loads the .NET runtime that the window of pywebview uses
    except Exception as exc:  # noqa: BLE001 - every failure means: no window
        # the message is enough; formatting the traceback of an ImportError fails on Python 3.15 when sys.path
        # holds a file (traceback._find_incompatible_extension_module raises NotADirectoryError)
        logging.error("the window of pyX2Cscope cannot open: .NET (pythonnet) does not load: %s", exc)
        return f".NET could not be loaded ({exc})"
    return None


def _browser_instead(url: str, problem: str):
    """Open the app in the default browser and keep it running until the user closes the message."""
    webbrowser.open(url)
    text = (f"The pyX2Cscope window could not open: {problem}\n\n"
            f"pyX2Cscope runs in your web browser instead: {url}\n\n"
            "Close this message to stop pyX2Cscope.")
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, WINDOW_TITLE, _MB_ICONWARNING)
    else:
        print(text)
        input("Press Enter to stop pyX2Cscope.")


def _shutdown_desktop(core, remote, server, thread: threading.Thread):
    """Stop everything after the last window closed, then end the process.

    The backend is stopped explicitly (each step bounded in time): the external listener, the app
    (autosave of the session, disconnect, scripts, loggers) and the web server. Then the process ends
    with ``os._exit``: on Windows, unloading the .NET runtime of pywebview (pythonnet) at interpreter
    exit can block forever, which kept a pyX2Cscope without a window running and holding its ports.
    """
    for name, step in (("external listener", remote.shutdown), ("app", core.shutdown)):
        worker = threading.Thread(target=step, name=f"pyx2cscope-stop-{name}", daemon=True)
        worker.start()
        worker.join(SHUTDOWN_STEP_S)
        if worker.is_alive():
            logging.warning("stopping the %s took longer than %s s; continuing", name, SHUTDOWN_STEP_S)
    server.should_exit = True
    thread.join(SHUTDOWN_STEP_S)
    if thread.is_alive():
        server.force_exit = True          # open connections: close without waiting
        thread.join(SHUTDOWN_STEP_S)
    if core.restart_requested and core.updater.kind != "exe":
        # restart after a pip update (the executable update starts pyX2Cscope again itself, after copying)
        try:
            flags = subprocess.DETACHED_PROCESS if os.name == "nt" else 0
            subprocess.Popen(core.updater.restart_args(), creationflags=flags, close_fds=True,  # noqa: S603
                             start_new_session=os.name != "nt")
        except OSError:
            logging.exception("could not start pyX2Cscope again")
    logging.shutdown()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (AttributeError, OSError, ValueError):
            pass
    os._exit(0)


ICON_FILE = os.path.join(os.path.dirname(__file__), "img", "pyx2cscope.ico")
ICON_PNG = os.path.join(os.path.dirname(__file__), "static", "logo.png")
APP_USER_MODEL_ID = "Microchip.pyX2Cscope"
_WM_SETICON = 0x0080
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_LR_DEFAULTSIZE = 0x0040


def _windows_app_id():
    """Give the process its own taskbar identity (Windows), so the taskbar shows the window icon, not Python's."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        logging.debug("could not set the AppUserModelID", exc_info=True)


def _with_icon(window):
    """Show the pyX2Cscope logo as icon of a window (title bar, taskbar, Alt+Tab) on Windows.

    pywebview takes the icon of the executable on Windows: with ``python -m pyx2cscope`` that is the
    Python icon. The icon is set with WM_SETICON once the window exists (the frozen executable has it
    already). Other systems get it with ``webview.start(icon=...)``.
    """
    if os.name != "nt" or not os.path.isfile(ICON_FILE):
        return window

    def shown():
        try:
            import ctypes

            hwnd = int(window.native.Handle.ToInt64())
            user32 = ctypes.windll.user32
            user32.LoadImageW.restype = ctypes.c_void_p
            user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            for kind, size in ((1, 0), (0, 16)):          # ICON_BIG (default size), ICON_SMALL (16 px)
                flags = _LR_LOADFROMFILE | (_LR_DEFAULTSIZE if size == 0 else 0)
                icon = user32.LoadImageW(None, ICON_FILE, _IMAGE_ICON, size, size, flags)
                if icon:
                    user32.SendMessageW(hwnd, _WM_SETICON, kind, icon)
        except Exception:  # noqa: BLE001 - only the icon
            logging.debug("could not set the window icon", exc_info=True)

    window.events.shown += shown
    return window


class _DashboardWindowApi:
    """Functions the dashboard can call in its desktop window (``window.pywebview.api``).

    pywebview exposes every public attribute of this object to JavaScript and walks into it, so the
    window is kept in a private attribute (a public one makes it walk the native window: endless errors).
    """

    def __init__(self):
        self._window: Any = None

    def toggle_fullscreen(self):
        """Switch the dashboard window to fullscreen and back."""
        if self._window is not None:
            self._window.toggle_fullscreen()
        return True

    def choose_file(self, mode: str, kind: str, directory: Optional[str] = None, filename: Optional[str] = None):
        """Show the native file dialog on the dashboard window, which stays in front; None if cancelled."""
        return _choose_file(self._window, mode, kind, directory, filename)


def _dashboard_window(base: str):
    """Create a dashboard window that can switch itself to fullscreen."""
    import webview

    api = _DashboardWindowApi()
    api._window = webview.create_window(f"{WINDOW_TITLE} Dashboard", f"{base}/dashboard", width=DASHBOARD_WINDOW_SIZE[0],
                                        height=DASHBOARD_WINDOW_SIZE[1], min_size=MIN_WINDOW_SIZE, js_api=api)
    _with_icon(api._window)
    return api._window


class _WindowApi:
    """Functions the frontend can call in the desktop window (``window.pywebview.api``)."""

    def __init__(self, base: str):
        self._base = base
        self._window: Any = None          # private: pywebview would walk a public native window

    def choose_file(self, mode: str, kind: str, directory: Optional[str] = None, filename: Optional[str] = None):
        """Show the native file dialog on the main window; None if cancelled."""
        return _choose_file(self._window, mode, kind, directory, filename)

    def open_dashboard(self):
        """Open the dashboard in a second window."""
        _dashboard_window(self._base)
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
        _with_icon(webview.create_window(f"{WINDOW_TITLE} – {host}:{port}", f"{base}/", width=WINDOW_SIZE[0],
                                         height=WINDOW_SIZE[1], min_size=MIN_WINDOW_SIZE))
        return {"ok": True, "url": f"{base}/"}

    def open_url(self, url: str):
        """Open a web page (documentation, GitHub) in the system browser; only http(s) addresses."""
        if not isinstance(url, str) or not url.lower().startswith(("https://", "http://")):
            return False
        return webbrowser.open(url)
