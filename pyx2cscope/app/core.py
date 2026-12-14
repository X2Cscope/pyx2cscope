"""The application backend without the web layer: one target connection and every service on it."""

import json
import logging
import os
import threading
import time
from typing import Any, Callable, Dict, Optional, Sequence

from pyx2cscope.app import sessions
from pyx2cscope.app.dashboard import (
    DASHBOARD_FORMAT,
    DASHBOARD_SUFFIX,
    DASHBOARD_VERSION,
    DashboardService,
    NotArmedError,
    resolve_widget_paths,
)
from pyx2cscope.app.device import ConnectionParams, Device
from pyx2cscope.app.events import EventBus
from pyx2cscope.app.files import FileAccess
from pyx2cscope.app.programmer import Programmer, ProgramSettings, project_defaults
from pyx2cscope.app.scope import MAX_SCOPE_CHANNELS, ScopeService
from pyx2cscope.app.scripting import ScriptRunner
from pyx2cscope.app.streaming import StreamService
from pyx2cscope.app.updates import Updater
from pyx2cscope.app.watch import WatchService

MIN_UPDATE_FREQUENCY_HZ = 1.0
MAX_UPDATE_FREQUENCY_HZ = 10_000_000.0
AUTOSAVE_PERIOD_S = 3.0
RECONNECT_DELAY_S = 1.0       # the target restarts after programming


def _merge_stream_channels(scope: Dict[str, Any], stream: Dict[str, Any]) -> Dict[str, Any]:
    """Sessions of the separate Stream view: its channels join the scope channels (Roll streams the scope).

    Stream channels that are not scope channels are added at the end, up to the eight channels of the scope.
    """
    channels = list(scope.get("channels") or [])
    known = {(c.get("name"), bool(c.get("sfr"))) for c in channels}
    for c in stream.get("channels") or []:
        key = (c.get("name"), bool(c.get("sfr")))
        if key[0] and key not in known and len(channels) < MAX_SCOPE_CHANNELS:
            channels.append({"name": key[0], "sfr": key[1]})
            known.add(key)
    merged = dict(scope, channels=channels)
    if "auto_sample_time" not in scope and "auto_stream_sample_time" in stream:
        merged["auto_sample_time"] = bool(stream["auto_stream_sample_time"])
    return merged


class AppCore:
    """Everything the clients share: connection, watch list, scope, stream, scripts, dashboard, session."""

    def __init__(self, desktop: bool = False, roots: Optional[Sequence[str]] = None,
                 scope_factory: Optional[Callable[..., Any]] = None, config_folder: Optional[str] = None,
                 autosave: bool = True):
        """Create the backend; nothing is connected and no thread runs until :meth:`start`.

        Args:
            desktop: True for the desktop window (native dialogs, unrestricted files).
            roots: Folders the remote file browser shares.
            scope_factory: Creates the X2CScope instance (tests use a fake, ``--demo`` the simulated target).
            config_folder: Folder for the recent sessions (default: the user configuration folder).
            autosave: Store the session for the next start (off for the demo: it keeps the user's last session).
        """
        self.autosave_enabled = autosave
        self.bus = EventBus()
        self.device = Device(self.bus, scope_factory)
        self.watch = WatchService(self.device)
        self.scope = ScopeService(self.device)
        self.stream = StreamService(self.device)
        self.scripts = ScriptRunner(self.device)
        self.dashboard = DashboardService(self.device)
        self.recent = sessions.RecentSessions(config_folder)
        # shared with other computers: --root or the working folder, the Settings, the folders of the files in use
        self.files = FileAccess(desktop, roots, self.recent.folder, in_use=lambda: [
            self.device.params.elf_file, self.session_path, self.dashboard_path, self.script_path])
        self.dashboard.check_path = self.files.check
        self.dashboard_path = ""
        self.programmer = Programmer(self.bus, self.recent.folder)
        self.updater = Updater(self.recent.folder, lambda status: self.bus.publish("update", status))
        # restart after an update: set by the launcher (desktop window); None: the user restarts pyX2Cscope
        self.restart: Optional[Callable[[], None]] = None
        self.restart_requested = False
        self.program_settings = ProgramSettings()
        self.session_path: Optional[str] = None
        self.session_name = ""
        self.script_path = ""
        self.settings: Dict[str, Any] = {"update_frequency_hz": 20_000.0}
        # every status, also the one published on connect, carries the session name
        self.device.status_extra = lambda: {"session_path": self.session_path, "session_name": self.session_name,
                                            "settings": self.settings, "session_modified": self.session_modified}
        self._apply_settings()
        self._autosaved = ""
        self._saved_key = ""              # the session as last opened from / saved to its file
        self.session_modified = False
        self._autosave_stop = threading.Event()
        self._autosave_thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ lifetime

    def start(self):
        """Start the polling threads and the autosave of the session."""
        self.watch.start()
        self.dashboard.start()
        self._autosave_stop.clear()
        self._autosave_thread = threading.Thread(target=self._autosave_loop, name="pyx2cscope-autosave", daemon=True)
        self._autosave_thread.start()

    def autosave(self) -> bool:
        """Store the session for the next start if it changed since the last autosave.

        Returns:
            bool: True if it was written.
        """
        if not self.autosave_enabled:
            return False
        data = dict(self.session(), session_path=self.session_path)
        key = json.dumps(data, sort_keys=True, default=str)
        if key == self._autosaved:
            return False
        try:
            self.recent.save_autosave(data)
        except OSError:
            logging.exception("autosave failed")
            return False
        self._autosaved = key
        return True

    def _session_key(self) -> str:
        return json.dumps(self.session(), sort_keys=True, default=str)

    def mark_saved(self):
        """The open session equals its file now (opened or saved)."""
        self._saved_key = self._session_key()
        self._update_modified()

    def _update_modified(self):
        """Publish the status when the session starts or stops differing from its file (top bar)."""
        modified = bool(self.session_path) and self._session_key() != self._saved_key
        if modified != self.session_modified:
            self.session_modified = modified
            self.bus.publish("status", self.status())

    def _autosave_loop(self):
        while not self._autosave_stop.wait(AUTOSAVE_PERIOD_S):
            self.autosave()
            try:
                self._update_modified()
            except Exception:  # noqa: BLE001 - only the marker in the top bar
                logging.exception("could not compare the session with its file")

    def shutdown(self):
        """Stop everything, store the session for the next start and close the connection."""
        self._autosave_stop.set()
        self.autosave()
        self.programmer.cancel()
        self.scripts.stop()
        self.scope.stop()
        self.stream.stop()
        self.watch.stop()
        self.dashboard.stop()
        self.device.disconnect()
        self.updater.apply_on_exit()      # executable update: copies the new files once this process ended

    # ------------------------------------------------------------------ settings

    def _apply_settings(self):
        hz = float(self.settings.get("update_frequency_hz") or 20_000.0)
        hz = min(MAX_UPDATE_FREQUENCY_HZ, max(MIN_UPDATE_FREQUENCY_HZ, hz))
        self.settings["update_frequency_hz"] = hz
        self.scope.update_frequency_hz = hz
        self.stream.update_frequency_hz = hz

    def update_settings(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        """Change application settings.

        Args:
            changes: ``update_frequency_hz`` (call rate of X2Cscope_Update() on the target).

        Returns:
            Dict[str, Any]: All settings.
        """
        if "update_frequency_hz" in changes:
            self.settings["update_frequency_hz"] = float(changes["update_frequency_hz"])
        self._apply_settings()
        self.bus.publish("settings", self.settings)
        return dict(self.settings)

    # ------------------------------------------------------------------ connection

    def connect(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Connect with the given parameters (the variable file must be an allowed path).

        Args:
            params: :class:`~pyx2cscope.app.device.ConnectionParams` fields.
        """
        connection = ConnectionParams.from_dict(params)
        connection.elf_file = self.files.check(connection.elf_file)
        self.scope.stop()
        self.stream.stop()
        status = self.device.connect(connection)
        self.watch.read_once(only_live=False)
        return status

    def status(self) -> Dict[str, Any]:
        """Return the connection status and the session name."""
        return self.device.status()

    # ------------------------------------------------------------------ sessions

    def session(self) -> Dict[str, Any]:
        """Return the current session (absolute paths)."""
        return {
            "name": self.session_name,
            "connection": self.device.params.to_dict(),
            "settings": dict(self.settings),
            "watch": self.watch.to_dict(),
            "scope": self.scope.config.to_dict(),
            "stream": {"channels": [{"name": n, "sfr": s} for n, s in zip(self.stream.channels, self.stream.sfr)],
                       **self.stream.settings},
            "dashboard": self.dashboard.to_dict(),
            "script": {"path": self.script_path},
            "program": self.program_settings.to_dict(),
        }

    def apply_session(self, data: Dict[str, Any], path: Optional[str] = None):
        """Load a session into the services (does not connect).

        Args:
            data: The session.
            path: Its file, or None.
        """
        self.session_name = data.get("name") or (os.path.basename(path).split(".")[0] if path else "")
        self.session_path = path
        # nothing of the previous session keeps running or stays on screen: captures, stream and recordings
        self.scope.stop()
        self.stream.stop()
        self.scope.clear_capture()
        self.device.params = ConnectionParams.from_dict(data.get("connection") or {})
        self.settings.update(data.get("settings") or {})
        self._apply_settings()
        self.watch.load(data.get("watch") or {})
        stream = data.get("stream") or {}
        scope = _merge_stream_channels(data.get("scope") or {}, stream)
        try:
            self.scope.set_config(scope)
        except ValueError:
            logging.exception("invalid scope configuration in the session")
        self.stream.load([c for c in stream.get("channels", []) if c.get("name")],
                         int(stream.get("stream_sample_time", 1)), bool(stream.get("auto_stream_sample_time", True)))
        self.dashboard.load(data.get("dashboard") or {})
        # a session without a script clears the script of the previous one
        self.script_path = (data.get("script") or {}).get("path") or ""
        try:
            self.program_settings = ProgramSettings.from_dict(data.get("program"))
        except (TypeError, ValueError):
            logging.exception("invalid program settings in the session")
            self.program_settings = ProgramSettings()
        self.bus.publish("script_state", dict(self.scripts.status(), session_script=self.script_path))
        self.bus.publish("program_info", self.program_info())
        self.bus.publish("status", self.status())     # the session name in the top bar
        self.bus.publish("session", self.session_info())

    def session_info(self) -> Dict[str, Any]:
        """Return the session with its file path and the recent list."""
        return {"path": self.session_path, "session": self.session(), "recent": self.recent.entries()}

    def open_session(self, path: str, connect: bool = False) -> Dict[str, Any]:
        """Open a session file.

        Args:
            path: The session file (an allowed path).
            connect: Connect with the session's connection afterwards.

        Returns:
            Dict[str, Any]: ``{"session", "missing", "status", "error"}``; ``missing`` lists files not found.
        """
        path = self.files.check(path)
        result = sessions.read(path)
        data = result["session"]
        keep_connection = False
        project_elf = ""
        if data.get("legacy"):
            # configuration file of an earlier version: only its sections replace the current ones. It names
            # no variable file: the ELF of the firmware project in its folder is used; without one, the
            # current connection stays (and the programmer would use the current firmware: not offered)
            current = self.session()
            new_connection = dict(data.get("connection") or {})
            if not new_connection.get("elf_file"):
                project_elf = sessions.find_project_elf(os.path.dirname(path))
                if project_elf:
                    new_connection["elf_file"] = project_elf
            keep_connection = not new_connection.get("elf_file") and self.device.connected
            merged_connection = dict(current["connection"], **new_connection)
            # the script is not kept: a file without one opens without a script
            data = dict(current, **{k: v for k, v in data.items() if k not in ("connection", "legacy")},
                        connection=merged_connection, name=os.path.basename(path).split(".")[0],
                        script=data.get("script") or {"path": ""},
                        program=current["program"] if keep_connection else {})
        if self.device.connected and not keep_connection:
            self.device.disconnect()
        self.apply_session(data, None if result["session"].get("legacy") else path)
        self.recent.add(path, data)
        error = None
        if keep_connection:
            self.watch.read_once(only_live=False)
        elif connect and not result["missing"]:
            try:
                self.connect(self.device.params.to_dict())
            except Exception as e:  # noqa: BLE001 - the session stays loaded
                error = str(e) or type(e).__name__
        self.mark_saved()                  # as in the file (a configuration file of an earlier version: no file)
        self.bus.publish("session", self.session_info())
        return {"session": self.session(), "missing": result["missing"], "status": self.status(), "error": error,
                "unknown": self.unknown_variables(), "project_elf": project_elf,
                # a configuration file without a variable file of its own: programming would flash another firmware
                "own_firmware": not (data.get("legacy") or result["session"].get("legacy")) or bool(project_elf),
                # a file of an earlier version: the GUI offers to rewrite it in the new format (upgrade_session)
                "legacy": bool(result["session"].get("legacy")), "legacy_path": path if result["session"].get("legacy") else None}

    def upgrade_session(self, path: str) -> str:
        """Rewrite a configuration file of an earlier version in the new session format, in place.

        The open session (already loaded from that file) is written to the same file and stays open
        from it, so Save writes there from now on. Earlier pyX2Cscope versions cannot read it anymore.

        Raises:
            ValueError: If the file is not a configuration file of an earlier version.
        """
        path = self.files.check(path)
        if not sessions.read(path)["session"].get("legacy"):
            raise ValueError(f"{os.path.basename(path)} is already in the new format")
        if not self.session_name:
            self.session_name = os.path.basename(path).split(".")[0]
        return self.save_session(path)

    def unknown_variables(self) -> list:
        """Return the watch and scope variables that are not in the loaded variable file (empty if not connected)."""
        if not self.device.connected:
            return []
        names = [(i.name, i.sfr) for i in self.watch.items] + [(c.name, c.sfr) for c in self.scope.config.channels]
        unknown = []
        for name, sfr in dict.fromkeys(names):
            try:
                self.device.variable(name, sfr)
            except Exception:  # noqa: BLE001 - unknown name or no answer
                unknown.append(name)
        return unknown

    def save_session(self, path: Optional[str] = None, name: Optional[str] = None) -> str:
        """Save the current session.

        Args:
            path: The file; None saves to the file it was opened from.
            name: A new session name.

        Returns:
            str: The file written.

        Raises:
            ValueError: If there is no path.
        """
        if name is not None:
            self.session_name = name
        path = path or self.session_path
        if not path:
            raise ValueError("choose a file for the session")
        path = sessions.write(self.session(), self.files.check(path))
        self.session_path = path
        if not self.session_name:
            self.session_name = os.path.basename(path).split(".")[0]
        self.recent.add(path, self.session())
        self.mark_saved()
        self.bus.publish("status", self.status())
        self.bus.publish("session", self.session_info())
        return path

    def new_session(self):
        """Start an empty session (disconnects)."""
        self.scripts.stop()
        self.device.disconnect()
        self.apply_session({}, None)
        self.mark_saved()

    # ------------------------------------------------------------------ dashboard files

    def save_dashboard(self, path: str) -> str:
        """Save the dashboard to a file (``.x2cd.json``).

        The file holds the widgets, the layout, the scope settings if a scope widget uses them, and the
        connection, so ``pyx2cscope --dashboard <file>`` can start with it.

        Returns:
            str: The file written.
        """
        if not path.lower().endswith(".json"):
            path += DASHBOARD_SUFFIX
        path = self.files.check(path)
        data: Dict[str, Any] = {"format": DASHBOARD_FORMAT, "version": DASHBOARD_VERSION, **self.dashboard.to_dict()}
        if any(w.kind in ("scope", "scopectl") for w in self.dashboard.widgets):
            data["scope"] = self.scope.config.to_dict()
        connection = self.device.params.to_dict()
        if connection.get("elf_file"):
            connection["elf_file"] = os.path.abspath(connection["elf_file"])
            try:
                connection["elf_file_relative"] = os.path.relpath(connection["elf_file"], os.path.dirname(path))
            except ValueError:            # other drive
                connection["elf_file_relative"] = None
            data["connection"] = connection
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
        self.dashboard_path = path
        self.dashboard.mark_saved(path)
        return path

    def open_dashboard(self, path: str, connect: bool = False, use_connection: bool = True) -> Dict[str, Any]:
        """Load a dashboard file (or the dashboard of a session file); disarms first.

        Its scope settings replace the current ones (unless a capture runs). Its connection is taken over
        while not connected (``use_connection``); with ``connect`` it also connects.

        Returns:
            Dict[str, Any]: The dashboard state with ``path``, ``missing`` (files not found) and ``error``.

        Raises:
            ValueError: If the file is not a dashboard or session.
        """
        path = self.files.check(path)
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("format") == sessions.SESSION_FORMAT:
            data = dict(data.get("dashboard") or {}, connection=data.get("connection"), scope=data.get("scope"))
            if not any(w.get("kind") in ("scope", "scopectl") for w in data.get("widgets", [])):
                data.pop("scope")
        elif not isinstance(data, dict) or data.get("format") != DASHBOARD_FORMAT:
            raise ValueError(f"{path} is not a pyX2Cscope dashboard")
        missing = sessions.resolve_paths(data, path)
        resolve_widget_paths(data, os.path.dirname(path))
        self.dashboard.arm()               # Read/write, with Restore counting from the opening
        self.dashboard.load(data)
        self.dashboard_path = path
        self.dashboard.mark_saved(path)
        if data.get("scope") and self.scope.state == "idle":
            try:
                self.scope.set_config(data["scope"])
            except ValueError:
                logging.exception("invalid scope settings in the dashboard file")
        error = None
        if use_connection and data.get("connection") and not self.device.connected:
            self.device.params = ConnectionParams.from_dict(data["connection"])
            self.bus.publish("status", self.status())
            if connect and not missing and self.device.params.elf_file:
                try:
                    self.connect(self.device.params.to_dict())
                except Exception as e:  # noqa: BLE001 - the dashboard stays loaded
                    error = str(e) or type(e).__name__
        return dict(self.dashboard.status(), path=path, missing=missing, error=error)

    # ------------------------------------------------------------------ script buttons of the dashboard

    def dashboard_script_start(self, widget_id: str) -> Dict[str, Any]:
        """Run the script of a dashboard script button (the session's script stays as it is).

        Scripts can write any target variable, so the dashboard must be armed.

        Raises:
            KeyError: If there is no such widget.
            ValueError: If it is not a script button, has no script or the script does not compile.
            NotArmedError: If the dashboard is not armed.
            RuntimeError: If a script is already running.
        """
        widget = self.dashboard.widget(widget_id)
        if widget.kind != "script":
            raise ValueError("not a script button")
        if not self.dashboard.armed:
            raise NotArmedError("the dashboard is read only: switch it to Read/write to run scripts")
        path = str(widget.props.get("path") or "").strip()
        if not path:
            raise ValueError("choose the script in the settings of the button")
        path = self.files.check(path)
        with open(path, encoding="utf-8") as f:
            source = f.read()
        try:
            self.scripts.run(source, path)
        except SyntaxError as e:
            raise ValueError(f"{os.path.basename(path)}, line {e.lineno}: {e.msg}") from e
        return self.scripts.status()

    def dashboard_script_stop(self, widget_id: str) -> Dict[str, Any]:
        """Ask the script of a dashboard script button to stop (only if that script runs)."""
        widget = self.dashboard.widget(widget_id)
        path = str(widget.props.get("path") or "")
        if self.scripts.running and path and os.path.normcase(os.path.abspath(path)) == os.path.normcase(self.scripts.path or ""):
            self.scripts.stop()
        return self.scripts.status()

    # ------------------------------------------------------------------ programming the target

    def effective_program_settings(self) -> ProgramSettings:
        """Return the session's program settings, empty fields filled from the firmware project."""
        settings = ProgramSettings.from_dict(self.program_settings.to_dict())
        defaults = project_defaults(self.device.params.elf_file)
        for key in ("hex_file", "device", "tool"):
            if not getattr(settings, key):
                setattr(settings, key, defaults[key])
        return settings

    def program_info(self) -> Dict[str, Any]:
        """Return what the Program panel shows: session settings, project defaults, tools and the last job."""
        return {"settings": self.program_settings.to_dict(),
                "defaults": project_defaults(self.device.params.elf_file),
                "effective": self.effective_program_settings().to_dict(),
                "tools": self.programmer.tools(), "state": self.programmer.status()}

    def set_program_settings(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        """Change the program settings of the session (HEX file, device, programmer, serial number).

        Raises:
            PermissionError: If the HEX file is outside the shared folders.
        """
        data = dict(self.program_settings.to_dict(), **{k: v for k, v in changes.items() if v is not None})
        settings = ProgramSettings.from_dict(data)
        if settings.hex_file:
            settings.hex_file = self.files.check(settings.hex_file)
        self.program_settings = settings
        info = self.program_info()
        self.bus.publish("program_info", info)
        return info

    def program(self, connect: bool = False) -> Dict[str, Any]:
        """Program the target in the background: close the connection, program, then connect again.

        Args:
            connect: Connect afterwards even if no connection was open (a session with a known connection).

        Returns:
            Dict[str, Any]: The state of the job.
        """
        settings = self.effective_program_settings()
        if settings.hex_file:
            settings.hex_file = self.files.check(settings.hex_file)
        reconnect = connect or self.device.connected
        params = self.device.params.to_dict()

        def before():
            # the programmer resets the target, and on starter kits it shares the USB device with the serial port
            self.scripts.stop()
            self.scope.stop()
            self.stream.stop()
            if self.device.connected:
                self.device.disconnect()

        def after(ok: bool) -> Optional[str]:
            if not ok or not reconnect or not params.get("elf_file"):
                return None
            time.sleep(RECONNECT_DELAY_S)
            self.connect(params)
            return "connected again"

        self.programmer.start(settings, before, after, work_dir=self.recent.folder)
        return self.programmer.status()

    def restore_last(self) -> bool:
        """Load the session of the last run (does not connect).

        Returns:
            bool: True if there was one.
        """
        data = self.recent.load_autosave()
        if not data:
            return False
        try:
            self.apply_session(data, None)
            self.session_path = data.get("session_path") or None
            self.mark_saved()          # compared from now on (changes of the last run are in the file or not)
        except Exception:  # noqa: BLE001 - a broken autosave must not stop the start
            logging.exception("could not restore the last session")
            return False
        return True
