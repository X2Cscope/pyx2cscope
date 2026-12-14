"""Web layer of the application: REST API, WebSocket events and the built frontend (FastAPI).

- REST (``/api/...``) for configuration and single actions; documented at ``/docs`` (OpenAPI).
- WebSocket ``/ws``: events as JSON text messages ``{"topic": ..., "data": ...}`` and the stream samples
  as binary messages (see :mod:`pyx2cscope.app.streaming`). A client may send
  ``{"type": "subscribe", "topics": [...]}`` to receive only some topics.
- ``/`` serves the main application, ``/dashboard`` the dashboard (both from ``pyx2cscope/app/static``).

Every endpoint that talks to the target is a plain function, so FastAPI runs it in a worker thread.
"""

import asyncio
import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import serial.tools.list_ports
from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import pyx2cscope
from mchplnet.errors import LNetError
from pyx2cscope.app.auth import AccessControl, Credentials, request_is_local
from pyx2cscope.app.core import AppCore
from pyx2cscope.app.dashboard import NotArmedError
from pyx2cscope.app.device import NotConnectedError, UnknownVariableError, json_value
from pyx2cscope.app.export import export_format, time_range, write_table
from pyx2cscope.app.files import FILE_KINDS
from pyx2cscope.app.remote import RemoteAccess
from pyx2cscope.app.watch import WatchItem

STATIC_DIR = Path(__file__).parent / "static"
CLIENT_QUEUE_SIZE = 4000
HTTP_BAD_REQUEST = 400
HTTP_FORBIDDEN = 403
HTTP_NOT_FOUND = 404
HTTP_CONFLICT = 409
HTTP_UNPROCESSABLE = 422
HTTP_BAD_GATEWAY = 502
RESTART_DELAY_S = 0.3
MAX_SCRIPT_BYTES = 2 * 1024 * 1024

NOT_BUILT_PAGE = """<!doctype html><title>pyX2Cscope</title>
<body style="font-family:sans-serif;margin:3em">
<h2>pyX2Cscope: the frontend is not built</h2>
<p>The backend runs (API documentation: <a href="/docs">/docs</a>), but <code>pyx2cscope/app/static</code>
has no built frontend. Build it with <code>npm install</code> and <code>npm run build</code> in
<code>frontend/</code>.</p></body>"""


# ---------------------------------------------------------------------- request bodies

class VariableRef(BaseModel):
    """A variable or peripheral register."""

    name: str
    sfr: bool = False


class WriteRequest(VariableRef):
    """A value to write."""

    value: float


class ScopeStart(BaseModel):
    """Start a capture."""

    single: bool = False


class StreamStart(BaseModel):
    """Start a stream."""

    channels: List[VariableRef] = Field(..., min_length=1, max_length=8)
    stream_sample_time: int = 1
    auto_stream_sample_time: bool = True


class PathRequest(BaseModel):
    """A file path on the machine running pyX2Cscope."""

    path: str


class ExportRequest(PathRequest):
    """Export to a file: format ``csv`` or ``m`` (MATLAB; default from the extension), optional time range."""

    format: Optional[str] = None
    t0: Optional[float] = None
    t1: Optional[float] = None


class SessionSave(BaseModel):
    """Save the session."""

    path: Optional[str] = None
    name: Optional[str] = None


class SessionOpen(PathRequest):
    """Open a session file."""

    connect: bool = False


class DashboardOpen(PathRequest):
    """Open a dashboard file."""

    connect: bool = False


class ScriptRun(BaseModel):
    """Run a script file, optionally saving the given source to it first."""

    path: str
    source: Optional[str] = None


class ScriptSave(PathRequest):
    """Save a script."""

    source: str


class ProgramSettingsRequest(BaseModel):
    """Program settings of the session; fields left out stay unchanged."""

    hex_file: Optional[str] = None
    device: Optional[str] = None
    tool: Optional[str] = None
    serial: Optional[str] = None
    supply_power: Optional[bool] = None
    supply_voltage: Optional[float] = None


class ProgramStart(BaseModel):
    """Program the target."""

    connect: bool = False


class ProgrammerPaths(BaseModel):
    """Which programmer tool to use and where it is (empty: find it automatically)."""

    backend: Optional[str] = None
    mplab: Optional[str] = None
    ipecmd: Optional[str] = None


class FileDialog(BaseModel):
    """Native file dialog (desktop only)."""

    mode: str = "open"
    kind: str = "any"
    directory: Optional[str] = None
    filename: Optional[str] = None


class DashboardWrite(BaseModel):
    """Write through a dashboard widget."""

    id: str
    value: float
    element: Optional[int] = None


# ---------------------------------------------------------------------- app

def _error(status: int, exc: Exception) -> JSONResponse:
    message = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
    return JSONResponse(status_code=status, content={"detail": message or type(exc).__name__})


def create_app(core: AppCore, static_dir: Optional[Path] = None, restore_last: bool = False,
               remote: Optional[RemoteAccess] = None) -> FastAPI:
    """Create the FastAPI application for a backend.

    Args:
        core: The backend.
        static_dir: Folder of the built frontend (default ``pyx2cscope/app/static``).
        restore_last: Load the session of the last run at startup.
        remote: The external access (password and listener); default: settings of the configuration folder.

    Returns:
        FastAPI: The application, to be run with uvicorn.
    """
    static_dir = Path(static_dir or STATIC_DIR)
    if remote is None:
        remote = RemoteAccess(core.recent.folder, Credentials(core.recent.folder))

    @asynccontextmanager
    async def lifespan(_app):
        loop = asyncio.get_running_loop()
        if restore_last:
            core.restore_last()
        core.start()
        remote.app = app
        await loop.run_in_executor(None, remote.apply)
        yield
        await loop.run_in_executor(None, remote.shutdown)
        await loop.run_in_executor(None, core.shutdown)

    app = FastAPI(title="pyX2Cscope", version=pyx2cscope.__version__, lifespan=lifespan,
                  description="Backend of the pyX2Cscope application: target connection, watch, scope, "
                              "streaming, scripts, sessions and dashboard.")
    app.state.core = core
    app.state.remote = remote

    for exc_type, status in ((NotConnectedError, HTTP_CONFLICT), (NotArmedError, HTTP_CONFLICT),
                             (UnknownVariableError, HTTP_NOT_FOUND), (FileNotFoundError, HTTP_NOT_FOUND),
                             (PermissionError, HTTP_FORBIDDEN), (ValueError, HTTP_UNPROCESSABLE),
                             (KeyError, HTTP_NOT_FOUND), (RuntimeError, HTTP_CONFLICT),
                             (OSError, HTTP_BAD_REQUEST), (LNetError, HTTP_BAD_GATEWAY)):
        # LNetError: the target refused a request or answered garbage (shown as message, not as a crash)
        app.add_exception_handler(exc_type, lambda _r, e, s=status: _error(s, e))

    _routes_general(app, core)
    _routes_remote(app, remote)
    _routes_variables(app, core)
    _routes_watch(app, core)
    _routes_scope(app, core)
    _routes_stream(app, core)
    _routes_scripts(app, core)
    _routes_program(app, core)
    _routes_update(app, core)
    _routes_files(app, core)
    _routes_sessions(app, core)
    _routes_dashboard(app, core)
    _routes_events(app, core)
    _routes_frontend(app, static_dir)
    # signed-in devices of other computers; the count is shown on this computer (topic "remote")
    remote.clients.on_change = lambda: core.bus.publish("remote", remote.status())
    app.add_middleware(AccessControl, credentials=remote.credentials, clients=remote.clients)
    return app


class RemoteSettings(BaseModel):
    """External access settings."""

    enabled: Optional[bool] = None
    port: Optional[int] = None


class SessionSettings(BaseModel):
    """How long a sign-in of another computer lasts."""

    hours: float


class SharedFolders(BaseModel):
    """The folders added in Settings for other computers (the whole list)."""

    folders: List[str]


class SignOutRequest(BaseModel):
    """Which device to sign out; without ``id`` every device of other computers."""

    id: Optional[str] = None


class PasswordRequest(BaseModel):
    """A new password for other computers."""

    password: str


def _local_only():
    if not request_is_local():
        raise HTTPException(HTTP_FORBIDDEN, "only the computer that runs pyX2Cscope can change this")


class UpdateSettings(BaseModel):
    """Update check settings; fields left out stay unchanged."""

    interval: Optional[str] = None
    auto_install: Optional[bool] = None
    skipped: Optional[str] = None


def _routes_update(app: FastAPI, core: AppCore):
    """Register the routes of the update check (changes only from the computer that runs pyX2Cscope)."""

    @app.get("/api/update", tags=["general"])
    def update_status():
        """Installed and newest version, settings and progress of an installation."""
        return dict(core.updater.status(), can_restart=core.restart is not None)

    @app.post("/api/update/check", tags=["general"])
    def update_check():
        """Look for a newer version now (PyPI, or GitHub for the executable)."""
        _local_only()
        return dict(core.updater.check(), can_restart=core.restart is not None)

    @app.put("/api/update/settings", tags=["general"])
    def update_settings(req: UpdateSettings):
        """How often to check (start, week, month, never), automatic installation, skip a version."""
        _local_only()
        return dict(core.updater.set_settings(req.interval, req.auto_install, req.skipped),
                    can_restart=core.restart is not None)

    @app.post("/api/update/install", tags=["general"])
    def update_install():
        """Install the newest version (pip) or download it (executable; installed when pyX2Cscope closes)."""
        _local_only()
        return dict(core.updater.install(), can_restart=core.restart is not None)

    @app.post("/api/update/restart", tags=["general"])
    def update_restart():
        """Close pyX2Cscope and start it again (desktop window), to use an installed update."""
        _local_only()
        if core.restart is None:
            raise HTTPException(HTTP_CONFLICT, "restart pyX2Cscope yourself to use the update")
        core.restart_requested = True
        threading.Timer(RESTART_DELAY_S, core.restart).start()     # answer the request first
        return {"restarting": True}


def _routes_remote(app: FastAPI, remote: RemoteAccess):
    """Register the routes of the external access (password, listener)."""

    @app.get("/api/remote", tags=["general"])
    def remote_status():
        """External access: settings, state, addresses for other computers, whether a password is set."""
        return dict(remote.status(), local=request_is_local())

    @app.put("/api/remote", tags=["general"])
    def remote_update(req: RemoteSettings):
        """Allow or stop access from other computers, change its port (only from this computer)."""
        _local_only()
        status = remote.update(req.enabled, req.port)
        app.state.core.bus.publish("remote", status)
        return dict(status, local=True)

    @app.put("/api/remote/password", tags=["general"])
    def set_password(req: PasswordRequest):
        """Set or change the password; every signed-in device is signed out (only from this computer)."""
        _local_only()
        remote.credentials.set_password(req.password)
        status = remote.password_changed()
        app.state.core.bus.publish("remote", status)
        return dict(status, local=True)

    @app.put("/api/remote/session", tags=["general"])
    def session_hours(req: SessionSettings):
        """How long a sign-in of another computer lasts; applies to new sign-ins (only from this computer)."""
        _local_only()
        remote.credentials.set_session_hours(req.hours)
        status = remote.status()
        app.state.core.bus.publish("remote", status)
        return dict(status, local=True)

    @app.post("/api/remote/signout", tags=["general"])
    def sign_out(req: Optional[SignOutRequest] = None):
        """End the sign-in of one device (``id`` of the device list) or of all devices of other computers.

        Their live connections are closed; they need the password again (only from this computer).
        """
        _local_only()
        if req is not None and req.id:
            remote.credentials.sign_out(req.id)
            remote.clients.forget(req.id)
        else:
            remote.credentials.sign_out_all()
            remote.clients.forget()
        status = remote.status()
        app.state.core.bus.publish("remote", status)
        return dict(status, local=True)

    @app.delete("/api/remote/password", tags=["general"])
    def clear_password():
        """Remove the password: other computers are refused (only from this computer)."""
        _local_only()
        remote.credentials.clear_password()
        status = remote.password_changed()
        app.state.core.bus.publish("remote", status)
        return dict(status, local=True)


def _routes_general(app: FastAPI, core: AppCore):
    """Register the routes of info, settings."""

    @app.get("/api/info", tags=["general"])
    def info():
        """Version, native dialogs or file browser, whether this client is local, shared folders, file kinds."""
        return {"version": pyx2cscope.__version__, "desktop": core.files.unrestricted, "local": request_is_local(),
                "roots": [str(r) for r in core.files.roots], "file_kinds": list(FILE_KINDS)}

    @app.get("/api/status", tags=["connection"])
    def status():
        """Connection status, device information and session."""
        return core.status()

    @app.get("/api/ports", tags=["connection"])
    def ports():
        """Serial ports of the machine running pyX2Cscope."""
        return [{"device": p.device, "description": p.description} for p in serial.tools.list_ports.comports()]

    @app.post("/api/connect", tags=["connection"])
    def connect(params: Dict[str, Any] = Body(..., examples=[{"elf_file": "app.elf", "interface": "serial",
                                                               "port": "AUTO", "baud_rate": 115200}])):
        """Connect to the target (fields of ConnectionParams: elf_file, interface serial/tcp/can, ...)."""
        try:
            return core.connect(params)
        except (NotConnectedError, FileNotFoundError, PermissionError, ValueError):
            raise
        except Exception as e:  # noqa: BLE001 - every interface error is a failed connection
            logging.exception("connect failed")
            raise HTTPException(HTTP_CONFLICT, f"connection failed: {e}") from e

    @app.post("/api/disconnect", tags=["connection"])
    def disconnect():
        """Close the connection."""
        core.device.disconnect()
        return core.status()

    @app.post("/api/reload", tags=["connection"])
    def reload():
        """Load the variable file again after a rebuild; watch list, scope and dashboard are kept."""
        core.scope.stop()
        core.stream.stop()
        return core.device.reload_variables()

    @app.get("/api/settings", tags=["general"])
    def get_settings():
        """Application settings."""
        return core.settings

    @app.put("/api/settings", tags=["general"])
    def put_settings(changes: Dict[str, Any] = Body(...)):
        """Change settings, e.g. ``update_frequency_hz``."""
        return core.update_settings(changes)


def _routes_variables(app: FastAPI, core: AppCore):
    """Register the routes of search, read, write."""

    @app.get("/api/variables", tags=["variables"])
    def variables(q: str = "", sfr: bool = False, limit: int = Query(200, ge=1, le=5000)):
        """Search variable or SFR names; returns the first matches and the total number of matches."""
        names, total = core.device.search(q, sfr, limit)
        return {"names": names, "total": total}

    @app.get("/api/variable", tags=["variables"])
    def variable(name: str, sfr: bool = False):
        """Type, size, range, bitfield and enum values of a variable."""
        return core.device.describe(name, sfr).to_dict()

    @app.post("/api/read", tags=["variables"])
    def read(ref: VariableRef):
        """Read a value from the target."""
        return {"name": ref.name, "value": json_value(core.device.read(ref.name, ref.sfr))}

    @app.post("/api/write", tags=["variables"])
    def write(req: WriteRequest):
        """Write a value to the target and read it back; the watch rows of the variable show the new value."""
        core.device.write(req.name, req.value, req.sfr)
        value = json_value(core.device.read(req.name, req.sfr))
        try:
            core.watch.refresh(req.name, req.sfr)     # also rows that are not live: the poller skips them
        except Exception:  # noqa: BLE001 - the write itself succeeded
            logging.exception("could not refresh the watch list after writing %s", req.name)
        return {"name": req.name, "value": value}


def _routes_watch(app: FastAPI, core: AppCore):
    """Register the routes of the watch list."""

    @app.get("/api/watch", tags=["watch"])
    def get_watch():
        """The watch list."""
        return core.watch.to_dict()

    @app.put("/api/watch", tags=["watch"])
    def put_watch(data: Dict[str, Any] = Body(...)):
        """Replace the watch list (``items`` and ``period_s``)."""
        core.watch.load(data)
        return core.watch.to_dict()

    @app.post("/api/watch/items", tags=["watch"])
    def add_watch(item: Dict[str, Any] = Body(..., examples=[{"name": "motor.speed", "sfr": False}])):
        """Add a variable to the watch list."""
        core.watch.add(WatchItem.from_dict(item))
        core.watch.read_once(only_live=False)
        return core.watch.to_dict()

    @app.patch("/api/watch/items", tags=["watch"])
    def update_watch(data: Dict[str, Any] = Body(...)):
        """Change live, scaling, offset or unit of an item (``name`` and ``sfr`` select it)."""
        core.watch.update(data["name"], bool(data.get("sfr", False)), data)
        return core.watch.to_dict()

    @app.delete("/api/watch/items", tags=["watch"])
    def remove_watch(name: str, sfr: bool = False):
        """Remove a variable from the watch list."""
        core.watch.remove(name, sfr)
        return core.watch.to_dict()

    @app.post("/api/watch/read", tags=["watch"])
    def read_watch():
        """Read every item now (also the ones that are not live)."""
        return core.watch.read_once(only_live=False)


def _routes_scope(app: FastAPI, core: AppCore):
    """Register the routes of triggered captures."""

    @app.get("/api/scope", tags=["scope"])
    def get_scope():
        """Scope state and configuration, and the last capture."""
        return dict(core.scope.status(), last=core.scope.last)

    @app.put("/api/scope/config", tags=["scope"])
    def put_scope(config: Dict[str, Any] = Body(...)):
        """Replace channels (max. 8), trigger and sample factor."""
        return core.scope.set_config(config).to_dict()

    @app.post("/api/scope/start", tags=["scope"])
    def start_scope(req: ScopeStart):
        """Start a single or continuous capture; a running stream is stopped (the scope captures or streams)."""
        core.stream.stop()
        core.scope.start(req.single)
        return core.scope.status()

    @app.post("/api/scope/stop", tags=["scope"])
    def stop_scope():
        """Stop capturing."""
        core.scope.stop()
        return core.scope.status()

    @app.post("/api/scope/export", tags=["scope"])
    def export_scope(req: ExportRequest):
        """Save the last capture as CSV or MATLAB script (``.m``); optionally only the time range t0 … t1."""
        last = core.scope.last
        if not last:
            raise HTTPException(HTTP_CONFLICT, "no capture yet")
        fmt = export_format(req.path, req.format)
        path = core.files.check(req.path)
        names = list(last["channels"])
        t = [last["t0"] + i * last["dt"] for i in range(last["samples"])]
        rows = time_range(t, req.t0, req.t1)
        columns = {n: [last["channels"][n][i] if i < len(last["channels"][n]) else None for i in rows] for n in names}
        count = write_table(path, [t[i] for i in rows], columns, fmt, "scope capture")
        return {"path": path, "samples": count}


def _routes_stream(app: FastAPI, core: AppCore):
    """Register the routes of scope streaming."""

    @app.get("/api/stream", tags=["stream"])
    def get_stream():
        """Stream state."""
        return core.stream.status()

    @app.post("/api/stream/start", tags=["stream"])
    def start_stream(req: StreamStart):
        """Start streaming 1 to 8 variables; a running capture is stopped (the scope captures or streams)."""
        core.scope.stop()
        core.stream.start([c.model_dump() for c in req.channels], req.stream_sample_time,
                          req.auto_stream_sample_time)
        return core.stream.status()

    @app.post("/api/stream/stop", tags=["stream"])
    def stop_stream():
        """Stop streaming."""
        core.stream.stop()
        return core.stream.status()

    @app.post("/api/stream/export", tags=["stream"])
    def export_stream(req: ExportRequest):
        """Save the stream recording (Roll) as CSV or MATLAB script (``.m``); optionally only t0 … t1.

        The values are scaled with the gain and offset of the scope channels, as in the plot.
        """
        fmt = export_format(req.path, req.format)
        path = core.files.check(req.path)
        scale = {c.name: (c.gain, c.offset) for c in core.scope.config.channels}
        return {"path": path, "samples": core.stream.export(path, fmt, req.t0, req.t1, scale)}


def _routes_scripts(app: FastAPI, core: AppCore):
    """Register the routes of the Scripting view."""

    @app.get("/api/script", tags=["scripts"])
    def script_status():
        """Script state and the script of the session."""
        return dict(core.scripts.status(), session_script=core.script_path)

    @app.get("/api/script/folder", tags=["scripts"])
    def script_folder(folder: str = ""):
        """The Python scripts of a folder (default: the folder of the session's script, else of the variable file)."""
        if not folder:
            # default: the session's script, else the variable file, else the first shared folder
            candidates = [os.path.dirname(p) for p in (core.script_path, core.device.params.elf_file) if p]
            candidates += [str(r) for r in core.files.roots] + [os.getcwd()]
            folder = next((c for c in candidates if os.path.isdir(c) and core.files.allowed(c)), "")
            if not folder:
                return {"folder": "", "files": []}
        base = core.files.check(folder)
        if not os.path.isdir(base):
            raise NotADirectoryError(base)
        names = sorted((n for n in os.listdir(base) if n.lower().endswith(".py") and not n.startswith(".")),
                       key=str.lower)
        return {"folder": base, "files": [os.path.join(base, n) for n in names]}

    @app.get("/api/script/template", tags=["scripts"])
    def script_template():
        """The template for a new script."""
        from importlib import resources

        source = resources.files("pyx2cscope.app.resources").joinpath("script_template.py").read_text(encoding="utf-8")
        return {"source": source}

    @app.get("/api/script/file", tags=["scripts"])
    def read_script(path: str):
        """Read a script file; it becomes the script of the session (run by the script bar)."""
        path = core.files.check(path)
        with open(path, encoding="utf-8") as f:
            source = f.read()
        core.script_path = path
        core.bus.publish("script_state", dict(core.scripts.status(), session_script=path))
        return {"path": path, "source": source}

    @app.put("/api/script/file", tags=["scripts"])
    def save_script(req: ScriptSave):
        """Save a script file."""
        if len(req.source.encode()) > MAX_SCRIPT_BYTES:
            raise ValueError("script too large")
        path = core.files.check(req.path)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(req.source)
        core.script_path = path
        core.bus.publish("script_state", dict(core.scripts.status(), session_script=path))
        return {"path": path}

    @app.post("/api/script/run", tags=["scripts"])
    def run_script(req: ScriptRun):
        """Run a script (saving ``source`` to ``path`` first, if given)."""
        path = core.files.check(req.path)
        if req.source is not None:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(req.source)
        with open(path, encoding="utf-8") as f:
            source = f.read()
        core.script_path = path
        core.scripts.run(source, path)
        return core.scripts.status()

    @app.post("/api/script/stop", tags=["scripts"])
    def stop_script():
        """Ask the running script to stop."""
        core.scripts.stop()
        return core.scripts.status()


def _routes_program(app: FastAPI, core: AppCore):
    """Register the routes that program the target (only for the computer that runs pyX2Cscope)."""

    @app.get("/api/program", tags=["program"])
    def program_info():
        """Program settings of the session, defaults from the firmware project, tools found, last job."""
        return core.program_info()

    @app.put("/api/program/settings", tags=["program"])
    def program_settings(req: ProgramSettingsRequest):
        """Change the HEX file, device, programmer or serial number of the session."""
        _local_only()
        return core.set_program_settings(req.model_dump())

    @app.get("/api/program/tools", tags=["program"])
    def program_tools():
        """The connected programmers (needs the MPLAB CLI; takes some seconds)."""
        _local_only()
        return core.programmer.list_connected()

    @app.put("/api/program/paths", tags=["program"])
    def program_paths(req: ProgrammerPaths):
        """Choose the programmer tool (auto, mplab, ipecmd) and set its path."""
        _local_only()
        tools = core.programmer.set_paths(req.model_dump())
        core.bus.publish("program_info", core.program_info())
        return tools

    @app.post("/api/program/start", tags=["program"])
    def program_start(req: ProgramStart):
        """Program the target: closes the connection, programs (erases the device) and connects again."""
        _local_only()
        return core.program(connect=req.connect)

    @app.post("/api/program/stop", tags=["program"])
    def program_stop():
        """Cancel programming."""
        _local_only()
        core.programmer.cancel()
        return core.programmer.status()


def _routes_files(app: FastAPI, core: AppCore):
    """Register the routes of file browser, dialogs, uploads."""

    @app.get("/api/files", tags=["files"])
    def list_files(path: str = "", kind: str = "any"):
        """List a folder for the built-in file browser (remote mode: only shared folders)."""
        return core.files.list_dir(path or None, kind)

    @app.get("/api/files/shared", tags=["files"])
    def shared_folders():
        """The folders other computers may use: ``[{"path", "source"}]``, source start/settings/in use."""
        return {"folders": core.files.shared()}

    @app.put("/api/files/shared", tags=["files"])
    def set_shared_folders(req: SharedFolders):
        """Replace the folders added in Settings (kept for the next start; only from this computer)."""
        _local_only()
        try:
            core.files.set_saved(req.folders)
        except (NotADirectoryError, ValueError) as exc:
            raise HTTPException(HTTP_BAD_REQUEST, str(exc)) from exc
        return {"folders": core.files.shared()}

    @app.post("/api/files/dialog", tags=["files"])
    def file_dialog(req: FileDialog):
        """Show the native file dialog (desktop only); ``path`` is null if cancelled."""
        return {"path": core.files.choose(req.mode, req.kind, req.directory, req.filename)}

    @app.post("/api/files/upload", tags=["files"])
    async def upload(request: Request, filename: str):
        """Copy a file from the browser to the upload folder of the server (raw request body)."""
        data = await request.body()
        path = await asyncio.get_running_loop().run_in_executor(None, core.files.save_upload, filename, data)
        return {"path": path}


def _routes_sessions(app: FastAPI, core: AppCore):
    """Register the routes of session files."""

    @app.get("/api/session", tags=["sessions"])
    def get_session():
        """The current session, its file and the recent sessions."""
        return core.session_info()

    @app.post("/api/session/new", tags=["sessions"])
    def new_session():
        """Start an empty session (disconnects)."""
        core.new_session()
        return core.session_info()

    @app.post("/api/session/open", tags=["sessions"])
    def open_session(req: SessionOpen):
        """Open a session file; ``missing`` lists files that were not found."""
        return core.open_session(req.path, req.connect)

    @app.post("/api/session/revert", tags=["sessions"])
    def revert_session():
        """Load the open session from its file again (discards the changes); connects again if connected."""
        if not core.session_path:
            raise HTTPException(HTTP_CONFLICT, "the session has no file yet: save it first")
        return core.open_session(core.session_path, connect=core.device.connected)

    @app.post("/api/session/upgrade", tags=["sessions"])
    def upgrade_session(req: PathRequest):
        """Rewrite a configuration file of an earlier version in the new format (the open session, same file)."""
        return {"path": core.upgrade_session(req.path)}

    @app.post("/api/session/save", tags=["sessions"])
    def save_session(req: SessionSave):
        """Save the session (to its file if no path is given)."""
        return {"path": core.save_session(req.path, req.name)}

    @app.delete("/api/session/recent", tags=["sessions"])
    def forget_session(path: str):
        """Remove a session from the recent list (the file is kept)."""
        core.recent.remove(path)
        return core.recent.entries()

    @app.put("/api/session/connection", tags=["sessions"])
    def put_connection(params: Dict[str, Any] = Body(...)):
        """Store connection parameters in the session without connecting."""
        from pyx2cscope.app.device import ConnectionParams

        if not core.device.connected:
            core.device.params = ConnectionParams.from_dict(params)
        return core.status()


def _routes_dashboard(app: FastAPI, core: AppCore):
    """Register the routes of widgets, Arm/Restore, writes."""

    @app.get("/api/dashboard", tags=["dashboard"])
    def get_dashboard():
        """Widgets and safety state."""
        return core.dashboard.status()

    @app.put("/api/dashboard", tags=["dashboard"])
    def put_dashboard(layout: Dict[str, Any] = Body(...)):
        """Replace the layout (``widgets``, ``poll_s``)."""
        core.dashboard.load(layout)
        return core.dashboard.status()

    @app.post("/api/dashboard/save", tags=["dashboard"])
    def save_dashboard(req: PathRequest):
        """Save the dashboard (widgets, layout, scope settings of scope widgets, connection) to a ``.x2cd.json`` file."""
        return {"path": core.save_dashboard(req.path)}

    @app.post("/api/dashboard/open", tags=["dashboard"])
    def open_dashboard(req: DashboardOpen):
        """Load a dashboard file (or a session file: its dashboard); disarms first."""
        return core.open_dashboard(req.path, connect=req.connect)

    @app.post("/api/dashboard/revert", tags=["dashboard"])
    def revert_dashboard():
        """Load the dashboard from its file again (discards the changes); switches to Read only."""
        if not core.dashboard_path:
            raise HTTPException(HTTP_CONFLICT, "the dashboard has no file yet: save it first")
        return core.open_dashboard(core.dashboard_path, connect=False)

    @app.get("/api/dashboard/file", tags=["dashboard"])
    def dashboard_file():
        """The dashboard file opened or saved last."""
        return {"path": core.dashboard_path}

    @app.post("/api/dashboard/widgets", tags=["dashboard"])
    def upsert_widget(widget: Dict[str, Any] = Body(...)):
        """Add a widget, or replace the widget with the same id."""
        if core.device.connected:
            refs = [(widget.get("name"), widget.get("sfr", False))] if widget.get("name") else []
            refs += [(v.get("name"), v.get("sfr", False)) for v in widget.get("vars") or [] if isinstance(v, dict)]
            for name, sfr in refs:
                core.device.variable(str(name), bool(sfr))
        return asdict(core.dashboard.upsert(widget))

    @app.post("/api/dashboard/script/{widget_id}/start", tags=["dashboard"])
    def dashboard_script_start(widget_id: str):
        """Run the script of a script button (armed only)."""
        return core.dashboard_script_start(widget_id)

    @app.post("/api/dashboard/script/{widget_id}/stop", tags=["dashboard"])
    def dashboard_script_stop(widget_id: str):
        """Ask the script of a script button to stop."""
        return core.dashboard_script_stop(widget_id)

    @app.post("/api/dashboard/logger/{widget_id}/start", tags=["dashboard"])
    def logger_start(widget_id: str):
        """Start the data logger of a logger widget."""
        return core.dashboard.logger_start(widget_id)

    @app.post("/api/dashboard/logger/{widget_id}/stop", tags=["dashboard"])
    def logger_stop(widget_id: str):
        """Stop a data logger."""
        return core.dashboard.logger_stop(widget_id)

    @app.post("/api/dashboard/logger/{widget_id}/pause", tags=["dashboard"])
    def logger_pause(widget_id: str, paused: bool = Query(True)):
        """Pause (``paused=true``) or resume a data logger."""
        return core.dashboard.logger_pause(widget_id, paused)

    @app.delete("/api/dashboard/widgets/{widget_id}", tags=["dashboard"])
    def remove_widget(widget_id: str):
        """Remove a widget."""
        core.dashboard.remove(widget_id)
        return core.dashboard.status()

    @app.post("/api/dashboard/arm", tags=["dashboard"])
    def arm():
        """Allow writes; values changed from now on can be restored."""
        core.dashboard.arm()
        return core.dashboard.status()

    @app.post("/api/dashboard/disarm", tags=["dashboard"])
    def disarm():
        """Stop accepting writes."""
        core.dashboard.disarm()
        return core.dashboard.status()

    @app.post("/api/dashboard/restore", tags=["dashboard"])
    def restore():
        """Write back every value changed since arming, then disarm."""
        return {"restored": core.dashboard.restore(), **core.dashboard.status()}

    @app.post("/api/dashboard/write", tags=["dashboard"])
    def dashboard_write(req: DashboardWrite):
        """Write through a widget (armed, within limits, ramped)."""
        return core.dashboard.write(req.id, req.value, req.element)


def _routes_events(app: FastAPI, core: AppCore):
    """Register the routes of the WebSocket."""

    @app.websocket("/ws")
    async def events(websocket: WebSocket):
        await websocket.accept()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(CLIENT_QUEUE_SIZE)
        topics: Dict[str, Any] = {"only": None}

        def deliver(topic, payload):
            only = topics["only"]
            if only is not None and topic not in only:
                return
            loop.call_soon_threadsafe(_put, topic, payload)

        def _put(topic, payload):
            if queue.full():
                if topic in ("stream", "status", "session"):
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                else:
                    return
            queue.put_nowait((topic, payload))

        unsubscribe = core.bus.subscribe(deliver)
        snapshot = await loop.run_in_executor(None, _snapshot, core)
        snapshot["remote"] = app.state.remote.status()
        for topic, payload in snapshot.items():
            await websocket.send_text(json.dumps({"topic": topic, "data": payload}))

        async def sender():
            while True:
                topic, payload = await queue.get()
                if isinstance(payload, (bytes, bytearray)):
                    await websocket.send_bytes(bytes(payload))
                else:
                    await websocket.send_text(json.dumps({"topic": topic, "data": payload}, default=str))

        send_task = asyncio.create_task(sender())
        try:
            while True:
                message = await websocket.receive_text()
                try:
                    request = json.loads(message)
                except ValueError:
                    continue
                if request.get("type") == "subscribe":
                    wanted = request.get("topics")
                    topics["only"] = set(wanted) if wanted else None
                elif request.get("type") == "ping":
                    await queue.put(("pong", {}))
        except WebSocketDisconnect:
            pass
        finally:
            unsubscribe()
            send_task.cancel()


def _routes_frontend(app: FastAPI, static_dir: Path):
    """Register the routes of the built frontend."""

    def page(name: str):
        file = static_dir / name
        if file.is_file():
            return FileResponse(file, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(NOT_BUILT_PAGE)

    @app.get("/", include_in_schema=False)
    def index():
        return page("index.html")

    @app.get("/dashboard", include_in_schema=False)
    def dashboard_page():
        return page("dashboard.html")

    if (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")
    for extra in ("logo.png", "favicon.ico"):
        if (static_dir / extra).is_file():
            app.add_api_route(f"/{extra}", lambda f=extra: FileResponse(static_dir / f), include_in_schema=False)


def _snapshot(core: AppCore) -> Dict[str, Any]:
    """Return the current state of every service, sent to a client when it connects."""
    snapshot = {
        "status": core.status(),
        "settings": core.settings,
        "watch_list": core.watch.to_dict(),
        "scope_state": core.scope.status(),
        "stream_state": core.stream.status(),
        "script_state": dict(core.scripts.status(), session_script=core.script_path),
        "dashboard_state": core.dashboard.status(),
        "session": core.session_info(),
        "program_info": core.program_info(),
        "update": dict(core.updater.status(), can_restart=core.restart is not None),
    }
    if core.programmer.output:
        snapshot["program_output"] = {"text": core.programmer.output, "replace": True}
    if core.scope.last:
        snapshot["scope"] = core.scope.last
    if core.scripts.history:
        snapshot["script_output"] = {"text": core.scripts.history, "replace": True}
    if core.watch.values:
        snapshot["watch"] = {"time": 0, "values": list(core.watch.values.values())}
    return snapshot


