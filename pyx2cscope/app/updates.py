"""Update check and installation of pyX2Cscope.

- **pip installation:** the newest version on PyPI; installing runs ``python -m pip install --upgrade
  "pyx2cscope[app]==<version>"`` with the Python that runs pyX2Cscope. It takes effect after a restart.
- **Executable (PyInstaller):** the newest GitHub release and its zip for this system
  (``pyX2Cscope_win_amd64_<tag>.zip``). Releases after 0.7.4 have no Linux executable: a Linux executable
  of an earlier release finds no zip and only reports the new version (install it with pip). Installing downloads and
  unpacks it; the files are copied over the program folder by a small script that runs after pyX2Cscope
  has closed (files of a running program cannot be replaced on Windows), then pyX2Cscope starts again.
- **Development checkout** (editable install, or the source tree): never installs; it only reports.

How often to check (every start, week, month, never) and automatic installation are settings of this
computer (``app_update.json`` in the configuration folder). Only pre-release-free versions count.
Network errors are logged and otherwise ignored: pyX2Cscope works offline.
"""

import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

import pyx2cscope

SETTINGS_FILE = "app_update.json"
PYPI_URL = "https://pypi.org/pypi/pyx2cscope/json"
GITHUB_LATEST_URL = "https://api.github.com/repos/X2Cscope/pyx2cscope/releases/latest"
RELEASES_PAGE = "https://github.com/X2Cscope/pyx2cscope/releases"
INTERVALS = {"start": 0, "week": 7 * 24 * 3600, "month": 30 * 24 * 3600, "never": None}
DEFAULT_INTERVAL = "week"
HTTP_TIMEOUT_S = 8.0
DOWNLOAD_TIMEOUT_S = 120.0
MAX_OUTPUT_CHARS = 20_000
PIP_TIMEOUT_S = 600.0
STARTUP_DELAY_S = 3.0           # let the window open before going online
USER_AGENT = f"pyX2Cscope/{pyx2cscope.__version__} (update check)"


def parse_version(text: str) -> Optional[Tuple[int, ...]]:
    """Return the numeric parts of a final version (``"0.7.4"`` -> ``(0, 7, 4)``); None for pre-releases."""
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(text).strip())
    return tuple(int(p) for p in match.group(1).split(".")) if match else None


def is_newer(candidate: str, current: str) -> bool:
    """True if ``candidate`` is a final version newer than ``current``.

    ``current`` may be a pre-release (``"1.0.0rc1"``): it is older than its final version, so a release
    candidate is offered the final release. Pre-releases are never offered as ``candidate``.
    """
    a = parse_version(candidate)
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)((?:a|b|rc|\.dev)\d*)?", str(current).strip())
    if a is None or match is None:
        return False
    b = tuple(int(p) for p in match.group(1).split("."))
    width = max(len(a), len(b))
    a, b = a + (0,) * (width - len(a)), b + (0,) * (width - len(b))
    return a >= b if match.group(2) else a > b


def install_kind() -> str:
    """How pyX2Cscope is installed: ``"exe"`` (PyInstaller), ``"pip"``, or ``"dev"`` (source / editable)."""
    if getattr(sys, "frozen", False):
        return "exe"
    package = os.path.dirname(os.path.abspath(pyx2cscope.__file__))
    # a source checkout: pyproject.toml next to the package (also with an egg-info of a develop install)
    if os.path.isfile(os.path.join(os.path.dirname(package), "pyproject.toml")):
        return "dev"
    try:
        from importlib import metadata

        dist = metadata.distribution("pyx2cscope")
        direct = dist.read_text("direct_url.json")
        if direct and json.loads(direct).get("dir_info", {}).get("editable"):
            return "dev"
        installed_at = os.path.normcase(os.path.abspath(str(dist.locate_file("pyx2cscope"))))
        if installed_at != os.path.normcase(package):
            return "dev"                   # runs from another copy than the installed package
    except Exception:  # noqa: BLE001 - not installed as a package
        return "dev"
    return "pip"


def _get_json(url: str) -> Dict[str, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:  # noqa: S310 - fixed https URLs
        return json.loads(response.read().decode("utf-8"))


def latest_pypi() -> Dict[str, Any]:
    """Newest final version on PyPI."""
    data = _get_json(PYPI_URL)
    versions = [v for v, files in (data.get("releases") or {}).items()
                if parse_version(v) and any(not f.get("yanked") for f in files or [])]
    latest = max(versions, key=parse_version) if versions else data.get("info", {}).get("version", "")
    return {"version": latest, "url": f"https://pypi.org/project/pyx2cscope/{latest}/", "notes": RELEASES_PAGE}


def _asset_name() -> str:
    return "pyX2Cscope_win_amd64_" if os.name == "nt" else "pyX2Cscope_linux_amd64_"


def latest_github() -> Dict[str, Any]:
    """Newest GitHub release and the zip of the executable for this system."""
    data = _get_json(GITHUB_LATEST_URL)
    tag = str(data.get("tag_name", ""))
    asset = next((a for a in data.get("assets", []) if str(a.get("name", "")).startswith(_asset_name())
                  and str(a.get("name", "")).endswith(".zip")), None)
    return {"version": tag.lstrip("v"), "url": data.get("html_url") or RELEASES_PAGE, "notes": data.get("html_url"),
            "asset_url": asset.get("browser_download_url") if asset else None,
            "asset_name": asset.get("name") if asset else None}


class Updater:
    """Checks for a newer version (in a thread) and installs it when asked."""

    def __init__(self, config_folder: str, publish: Callable[[Dict[str, Any]], None]):
        """Create the updater.

        Args:
            config_folder: Where the update settings are stored.
            publish: Called with the status after every change (topic ``update``).
        """
        self._file = os.path.join(config_folder, SETTINGS_FILE)
        self._publish = publish
        self.kind = install_kind()
        self.settings: Dict[str, Any] = {"interval": DEFAULT_INTERVAL, "auto_install": False, "last_check": 0.0,
                                         "skipped": "", "asked": False}
        self.settings.update(self._load())
        self.latest: Optional[Dict[str, Any]] = None
        self.state = "idle"                # idle, checking, installing, installed, error
        self.message = ""
        self.output = ""
        self.pending_script: Optional[str] = None
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ settings

    def _load(self) -> Dict[str, Any]:
        try:
            with open(self._file, encoding="utf-8") as f:
                data = json.load(f)
            return {k: data[k] for k in ("interval", "auto_install", "last_check", "skipped", "asked") if k in data}
        except (OSError, ValueError):
            return {}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self._file), exist_ok=True)
            with open(self._file, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except OSError:
            logging.exception("could not save the update settings")

    def set_settings(self, interval: Optional[str] = None, auto_install: Optional[bool] = None,
                     skipped: Optional[str] = None) -> Dict[str, Any]:
        """Change how often to check, automatic installation, or skip a version.

        Raises:
            ValueError: For an unknown interval.
        """
        if interval is not None:
            if interval not in INTERVALS:
                raise ValueError(f"interval must be one of {', '.join(INTERVALS)}")
            self.settings["interval"] = interval
        if auto_install is not None:
            self.settings["auto_install"] = bool(auto_install)
        if skipped is not None:
            self.settings["skipped"] = str(skipped)
        self.settings["asked"] = True
        self._save()
        return self.status()

    # ------------------------------------------------------------------ status

    def status(self) -> Dict[str, Any]:
        """What the GUI shows: installed and latest version, whether to offer it, settings, progress."""
        latest = self.latest or {}
        newer = bool(latest.get("version")) and is_newer(latest["version"], pyx2cscope.__version__)
        installable = newer and (self.kind == "pip" or (self.kind == "exe" and bool(latest.get("asset_url"))))
        return {
            "current": pyx2cscope.__version__, "kind": self.kind, "latest": latest.get("version") or None,
            "url": latest.get("url") or RELEASES_PAGE, "newer": newer, "installable": installable,
            "offer": newer and latest.get("version") != self.settings["skipped"],
            "interval": self.settings["interval"], "auto_install": bool(self.settings["auto_install"]),
            "last_check": self.settings["last_check"] or None, "asked": bool(self.settings["asked"]),
            "state": self.state, "message": self.message, "output": self.output[-MAX_OUTPUT_CHARS:],
            "restart_needed": self.state == "installed",
        }

    def _set(self, state: str, message: str = ""):
        self.state, self.message = state, message
        self._publish(self.status())

    # ------------------------------------------------------------------ check

    def due(self, now: Optional[float] = None) -> bool:
        """True if the interval since the last check has passed (never for "never")."""
        interval = INTERVALS.get(self.settings["interval"], INTERVALS[DEFAULT_INTERVAL])
        if interval is None:
            return False
        return (now or time.time()) - float(self.settings["last_check"] or 0) >= interval

    def check(self) -> Dict[str, Any]:
        """Ask PyPI (pip, dev) or GitHub (executable) for the newest version.

        Raises:
            OSError: If the server cannot be reached.
        """
        self._set("checking", "looking for a newer version")
        try:
            self.latest = latest_github() if self.kind == "exe" else latest_pypi()
        except (OSError, ValueError, urllib.error.URLError) as e:
            self._set("error", f"update check failed: {getattr(e, 'reason', e)}")
            raise OSError(self.message) from e
        self.settings["last_check"] = time.time()
        self._save()
        self._set("idle", "")
        return self.status()

    def check_at_start(self):
        """At start: check in the background if due, and install automatically if allowed."""
        if not self.due():
            return

        def run():
            time.sleep(STARTUP_DELAY_S)
            try:
                status = self.check()
            except OSError:
                logging.info("update check at start failed (offline?)")
                return
            if status["offer"] and status["installable"] and self.settings["auto_install"]:
                logging.info("installing pyX2Cscope %s automatically", status["latest"])
                self.install(wait=True)

        threading.Thread(target=run, name="pyx2cscope-update-check", daemon=True).start()

    # ------------------------------------------------------------------ install

    def install(self, wait: bool = False) -> Dict[str, Any]:
        """Install the newest version in a thread (pip) or prepare it (executable).

        Raises:
            RuntimeError: For a development checkout, without a newer version, or while installing.
        """
        status = self.status()
        if self.kind == "dev":
            raise RuntimeError("this pyX2Cscope runs from a source checkout: update it with git pull")
        if not status["installable"]:
            raise RuntimeError("no newer version to install" if not status["newer"]
                               else "no download of the executable for this system in the release")
        with self._lock:
            if self.state == "installing":
                raise RuntimeError("the update is already being installed")
            self.state = "installing"
        version = status["latest"]
        target = self._install_pip if self.kind == "pip" else self._install_exe
        self._thread = threading.Thread(target=self._run_install, args=(target, version),
                                        name="pyx2cscope-update", daemon=True)
        self._thread.start()
        if wait:
            self._thread.join()
        return self.status()

    def _run_install(self, target, version: str):
        self.output = ""
        self._set("installing", f"installing pyX2Cscope {version}")
        try:
            target(version)
            self._set("installed", f"pyX2Cscope {version} is installed: restart pyX2Cscope to use it")
        except Exception as e:  # noqa: BLE001 - shown in the GUI
            logging.exception("update failed")
            self._set("error", f"the update failed: {e}")

    def _install_pip(self, version: str):
        args = [sys.executable, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check",
                f"pyx2cscope[app]=={version}"]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(args, capture_output=True, text=True, timeout=PIP_TIMEOUT_S, creationflags=flags,
                                stdin=subprocess.DEVNULL, check=False)
        self.output = (result.stdout or "") + (result.stderr or "")
        if result.returncode != 0:
            last = [line for line in self.output.splitlines() if line.strip()][-1:] or ["pip failed"]
            raise RuntimeError(f"pip exit code {result.returncode}: {last[0]}")

    def _install_exe(self, version: str):
        """Download and unpack the release zip; the copy runs after exit (:meth:`apply_on_exit`)."""
        url = (self.latest or {}).get("asset_url")
        if not url or not str(url).startswith("https://github.com/"):
            raise RuntimeError("no download of the executable for this system")
        work = tempfile.mkdtemp(prefix="pyx2cscope_update_")
        archive = os.path.join(work, "update.zip")
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S) as response, \
                open(archive, "wb") as f:  # noqa: S310 - GitHub release asset
            while chunk := response.read(1 << 16):
                f.write(chunk)
        unpacked = os.path.join(work, "files")
        with zipfile.ZipFile(archive) as z:
            for member in z.namelist():                # no paths outside the target folder
                if member.startswith(("/", "\\")) or ".." in member.replace("\\", "/").split("/"):
                    raise RuntimeError(f"unexpected file in the update: {member}")
            z.extractall(unpacked)
        source = self._program_root(unpacked)
        self.pending_script = self._write_apply_script(work, source, os.path.dirname(sys.executable))
        self.output = f"downloaded {self.latest.get('asset_name')}; it is installed when pyX2Cscope closes"

    @staticmethod
    def _program_root(unpacked: str) -> str:
        """The folder of the unpacked zip that holds the executable."""
        exe = os.path.basename(sys.executable)
        for root, _dirs, files in os.walk(unpacked):
            if exe in files:
                return root
        raise RuntimeError(f"{exe} not found in the update")

    @staticmethod
    def _write_apply_script(work: str, source: str, target: str) -> str:
        """A script that waits for this process, copies the new files over the old ones and starts again."""
        pid = os.getpid()
        exe = os.path.join(target, os.path.basename(sys.executable))
        if os.name == "nt":
            script = os.path.join(work, "apply_update.cmd")
            lines = [
                "@echo off",
                f":wait\ntasklist /FI \"PID eq {pid}\" | find \"{pid}\" >nul && (timeout /t 1 /nobreak >nul & goto wait)",
                # copy only (no /MIR): files the user keeps in the folder (config.ini, logs) stay
                f"robocopy \"{source}\" \"{target}\" /E /R:3 /W:1 /NFL /NDL /NJH /NJS >nul",
                f"start \"\" \"{exe}\"",
            ]
            with open(script, "w", encoding="utf-8") as f:
                f.write("\r\n".join(lines) + "\r\n")
        else:
            script = os.path.join(work, "apply_update.sh")
            with open(script, "w", encoding="utf-8") as f:
                f.write(f"#!/bin/sh\nwhile kill -0 {pid} 2>/dev/null; do sleep 1; done\n"
                        f"cp -a \"{source}/.\" \"{target}/\"\n\"{exe}\" >/dev/null 2>&1 &\n")
            os.chmod(script, 0o755)  # noqa: S103 - own script in a private temp folder
        return script

    def apply_on_exit(self):
        """Start the prepared copy script of an executable update (called while pyX2Cscope closes)."""
        if not self.pending_script:
            return
        script, self.pending_script = self.pending_script, None
        try:
            if os.name == "nt":
                flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
                subprocess.Popen(["cmd", "/c", script], creationflags=flags, close_fds=True)  # noqa: S607
            else:
                subprocess.Popen(["/bin/sh", script], start_new_session=True, close_fds=True)  # noqa: S607
        except OSError:
            logging.exception("could not start the update")

    def restart_args(self) -> List[str]:
        """Command line that starts pyX2Cscope again with the same arguments."""
        if self.kind == "exe":
            return [sys.executable, *sys.argv[1:]]
        return [sys.executable, "-m", "pyx2cscope", *sys.argv[1:]]
