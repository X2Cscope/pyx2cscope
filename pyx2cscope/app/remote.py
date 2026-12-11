"""External access: a second listener on all network addresses, switched on and off while the app runs.

The app always listens on this computer (the desktop window on a random loopback port, ``-w`` on
``localhost:5000``). External access adds a listener on ``0.0.0.0:<port>`` for other computers; they sign
in with the password (:mod:`pyx2cscope.app.auth`). The choice is kept in ``app_settings.json`` in the user
configuration folder, so external access is back after a restart.
"""

import json
import logging
import os
import socket
import threading
import time
from typing import Any, Dict, List, Optional

from pyx2cscope.app.auth import Credentials, RemoteClients

SETTINGS_FILE = "app_settings.json"
DEFAULT_PORT = 5000
ALL_ADDRESSES = "0.0.0.0"
START_TIMEOUT_S = 10.0
STOP_TIMEOUT_S = 5.0
GRACEFUL_SHUTDOWN_S = 2
MIN_PORT = 1
MAX_PORT = 65535


def network_addresses() -> List[str]:
    """Return the host name and the IPv4 addresses other computers can use to reach this one."""
    names = [socket.gethostname()]
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if not address.startswith("127.") and address not in names:
                names.append(address)
    except OSError:
        pass
    return names


def _port_free(port: int) -> bool:
    """Return True if nothing listens on ``port`` on any address."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((ALL_ADDRESSES, port))
        except OSError:
            return False
    return True


class RemoteAccess:
    """The external listener and its settings."""

    def __init__(self, folder: str, credentials: Credentials, main_host: str = "127.0.0.1", main_port: int = 0):
        """Load the settings; nothing listens until :meth:`apply`.

        Args:
            folder: The user configuration folder.
            credentials: The password store (external access needs a password).
            main_host: Address of the main listener (``0.0.0.0`` when started with ``--host 0.0.0.0``).
            main_port: Port of the main listener.
        """
        self.folder = folder
        self.credentials = credentials
        self.clients = RemoteClients()
        self.main_host = main_host
        self.main_port = main_port
        self.app = None
        self.enabled = False
        self.port = DEFAULT_PORT
        self.error: Optional[str] = None
        self._server = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._load()

    @property
    def settings_path(self) -> str:
        """The settings file."""
        return os.path.join(self.folder, SETTINGS_FILE)

    def _load(self):
        try:
            with open(self.settings_path, encoding="utf-8") as f:
                data = json.load(f).get("remote", {})
            self.enabled = bool(data.get("enabled", False))
            self.port = int(data.get("port", DEFAULT_PORT))
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self):
        try:
            with open(self.settings_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        data["remote"] = {"enabled": self.enabled, "port": self.port}
        os.makedirs(self.folder, exist_ok=True)
        with open(self.settings_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    @property
    def main_is_external(self) -> bool:
        """True if the main listener already accepts other computers (``--host 0.0.0.0``)."""
        from pyx2cscope.app.auth import host_is_loopback

        return not host_is_loopback(self.main_host)

    @property
    def running(self) -> bool:
        """True while the external listener accepts connections."""
        server = self._server
        return bool(server and server.started and self._thread and self._thread.is_alive())

    def status(self) -> Dict[str, Any]:
        """Return settings and state for the Settings view."""
        external = self.main_is_external or self.running
        port = self.main_port if self.main_is_external else self.port
        return {
            "enabled": self.enabled, "port": self.port, "running": self.running, "error": self.error,
            "password_set": self.credentials.password_set, "main_is_external": self.main_is_external,
            "urls": [f"http://{name}:{port}/" for name in network_addresses()] if external else [],
            "session_hours": self.credentials.session_hours,
            # "id" names the sign-in for "sign out this device"; without the signature it is no cookie
            "clients": [{k: c[k] for k in ("id", "name", "address", "agent", "since", "last_seen", "expires",
                                           "connected")}
                        for c in self.clients.active()],
        }

    def update(self, enabled: Optional[bool] = None, port: Optional[int] = None) -> Dict[str, Any]:
        """Change the settings and start or stop the listener.

        Args:
            enabled: Allow access from other computers.
            port: The port of the external listener.

        Returns:
            Dict[str, Any]: The status.

        Raises:
            ValueError: If the port is invalid, or access is enabled without a password.
        """
        if port is not None:
            port = int(port)
            if not MIN_PORT <= port <= MAX_PORT:
                raise ValueError("the port must be 1 ... 65535")
            if port == self.main_port and not self.main_is_external:
                raise ValueError(f"port {port} is used by this pyX2Cscope already, choose another")
        if enabled and not self.credentials.password_set:
            raise ValueError("set a password before allowing access from other computers")
        with self._lock:
            if port is not None:
                self.port = port
            if enabled is not None:
                self.enabled = bool(enabled)
            self._save()
        return self.apply()

    def apply(self) -> Dict[str, Any]:
        """Start or stop the listener as the settings say (also called at start).

        Returns:
            Dict[str, Any]: The status.
        """
        with self._lock:
            wanted = self.enabled and self.credentials.password_set and not self.main_is_external
            if self.running and (not wanted or self._server.config.port != self.port):
                self._stop()
            if wanted and not self.running:
                self._start()
            elif not wanted:
                self.error = None
        return self.status()

    def _start(self):
        import uvicorn

        if self.app is None:
            self.error = "the server is not ready"
            return
        self.error = None
        if not _port_free(self.port):
            # checked first: uvicorn would print its own "[Errno 10048]" error line to the console
            self.error = (f"port {self.port} is used by another program (another pyX2Cscope with access from other "
                          "computers, or pyx2cscope -w?); choose another port")
            logging.warning(self.error)
            return
        # open connections (a browser on another computer) delay the stop at most GRACEFUL_SHUTDOWN_S
        config = uvicorn.Config(self.app, host=ALL_ADDRESSES, port=self.port, log_level="warning", lifespan="off",
                                timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S)
        server = uvicorn.Server(config)   # signal handlers are only installed in the main thread
        thread = threading.Thread(target=server.run, name="pyx2cscope-external", daemon=True)
        thread.start()
        deadline = time.monotonic() + START_TIMEOUT_S
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.05)
        if not server.started:
            server.should_exit = True
            self.error = f"could not listen on port {self.port} (is it used by another program?)"
            logging.error(self.error)
            return
        self._server, self._thread = server, thread
        logging.info("external access on port %s", self.port)

    def _stop(self):
        server, thread = self._server, self._thread
        self._server = self._thread = None
        if server:
            server.should_exit = True
        if thread:
            thread.join(STOP_TIMEOUT_S)

    def shutdown(self):
        """Stop the listener (the settings are kept)."""
        with self._lock:
            self._stop()

    def password_changed(self) -> Dict[str, Any]:
        """Apply the settings after the password was set or removed."""
        if not self.credentials.password_set and self.enabled:
            with self._lock:
                self.enabled = False
                self._save()
        return self.apply()
