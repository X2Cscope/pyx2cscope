"""Session files and the list of recent sessions.

A session holds everything of one project: the connection and its variable file, the watch list, the
scope and stream settings, the dashboard and the script. Every file path is stored twice: absolute and
relative to the session file, so a project folder that was moved or copied still works.
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

SESSION_FORMAT = "pyx2cscope-session"
SESSION_VERSION = 1
SESSION_SUFFIX = ".json"          # sessions are recognised by "format", not by the name (".x2cs.json" opens too)
MAX_RECENT = 12
RECENT_FILE = "app_recent_sessions.json"
AUTOSAVE_FILE = "app_last_session.json"
# Keys of a session that hold file paths: (section, key)
def find_project_elf(folder: str) -> str:
    """Return the ELF file the firmware project in ``folder`` builds, or ``""``.

    Configuration files of earlier versions do not name the variable file. They are usually saved in
    the firmware project, so its ELF file is the one they belong to: the ``imagePath`` of the
    ``.vscode/*.mplab.json`` (MPLAB extension for VS Code), else the newest ``*.elf`` built in ``out/``
    or ``*.X/dist/`` of that folder.
    """
    from pathlib import Path

    from pyx2cscope.utils.vscode import VSCodeTaskError, find_mplab_project, get_elf_images

    root = Path(folder)
    try:
        for _name, image in get_elf_images(find_mplab_project(root)):
            candidate = (root / image).resolve()
            if candidate.is_file():
                return str(candidate)
    except (VSCodeTaskError, OSError, ValueError):
        pass
    found = [p for pattern in ("out/*/*.elf", "*.X/dist/*/production/*.elf", "dist/*/production/*.elf")
             for p in root.glob(pattern) if p.is_file()]
    return str(max(found, key=lambda p: p.stat().st_mtime)) if found else ""


PATH_KEYS = (("connection", "elf_file"), ("script", "path"), ("program", "hex_file"))


def config_dir() -> str:
    """Return the user configuration folder of pyX2Cscope (created if needed)."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, "Microchip", "pyX2Cscope")
    os.makedirs(path, exist_ok=True)
    return path


def _relative(path: str, start: str) -> Optional[str]:
    try:
        return os.path.relpath(path, start)
    except ValueError:        # other drive on Windows
        return None


def to_file(session: Dict[str, Any], session_path: str) -> Dict[str, Any]:
    """Return the session as stored in a file: format marker and the relative paths added.

    Args:
        session: The session (absolute paths).
        session_path: Where it is saved.
    """
    data = json.loads(json.dumps(session))
    data["format"] = SESSION_FORMAT
    data["version"] = SESSION_VERSION
    data["saved_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    base = os.path.dirname(os.path.abspath(session_path))
    for section, key in PATH_KEYS:
        part = data.get(section) or {}
        path = part.get(key)
        if path:
            part[key] = os.path.abspath(path)
            part[key + "_relative"] = _relative(part[key], base)
    return data


def resolve_paths(data: Dict[str, Any], session_path: Optional[str]) -> List[Dict[str, Any]]:
    """Find the files of a loaded session: the absolute path, or else the relative one.

    Updates the paths in ``data`` in place.

    Args:
        data: The loaded session.
        session_path: The session file (None for the autosave).

    Returns:
        List[Dict[str, Any]]: The files that were not found, with the paths that were tried.
    """
    missing = []
    base = os.path.dirname(os.path.abspath(session_path)) if session_path else None
    for section, key in PATH_KEYS:
        part = data.get(section) or {}
        path = part.get(key)
        if not path:
            continue
        candidates = [path]
        rel = part.get(key + "_relative")
        if rel and base:
            candidates.append(os.path.normpath(os.path.join(base, rel)))
        found = next((c for c in candidates if os.path.isfile(c)), None)
        if found:
            part[key] = os.path.abspath(found)
        else:
            missing.append({"section": section, "key": key, "tried": candidates})
    return missing


def read(path: str) -> Dict[str, Any]:
    """Read a session file and resolve its paths.

    Args:
        path: The session file.

    Returns:
        Dict[str, Any]: ``{"session": ..., "missing": [...]}``.

    Configuration files of earlier pyX2Cscope versions are converted (see :mod:`pyx2cscope.app.legacy`);
    their session has ``"legacy": True`` and only the sections found in the file.

    Raises:
        ValueError: If the file is neither a session nor a configuration file of an earlier version.
    """
    from pyx2cscope.app import legacy

    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if legacy.is_legacy(data) and (not isinstance(data, dict) or data.get("format") != SESSION_FORMAT):
        data = legacy.convert(data)
    elif not isinstance(data, dict) or data.get("format") != SESSION_FORMAT:
        raise ValueError(f"{path} is not a pyX2Cscope session or configuration file")
    missing = resolve_paths(data, path)
    return {"session": data, "missing": missing}


def write(session: Dict[str, Any], path: str) -> str:
    """Save a session file.

    Args:
        session: The session.
        path: The file; ``.json`` is added if it has no ``.json`` suffix.

    Returns:
        str: The absolute path written.
    """
    if not path.lower().endswith(".json"):
        path += SESSION_SUFFIX
    path = os.path.abspath(path)
    data = to_file(session, path)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)
    return path


class RecentSessions:
    """The most recently opened or saved session files, most recent first."""

    def __init__(self, folder: Optional[str] = None):
        """Load the list.

        Args:
            folder: Where the list is kept (default: :func:`config_dir`).
        """
        self.folder = folder or config_dir()
        self.file = os.path.join(self.folder, RECENT_FILE)
        self._entries: List[Dict[str, Any]] = self._load()

    def _load(self) -> List[Dict[str, Any]]:
        try:
            with open(self.file, encoding="utf-8") as f:
                data = json.load(f)
            return [e for e in data.get("sessions", []) if isinstance(e, dict) and e.get("path")]
        except (OSError, ValueError):
            return []

    def _save(self):
        os.makedirs(self.folder, exist_ok=True)
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "sessions": self._entries}, f, indent=2)

    def entries(self) -> List[Dict[str, Any]]:
        """Return the entries, each with ``exists`` (the file is still there)."""
        return [dict(e, exists=os.path.isfile(e["path"])) for e in self._entries]

    def add(self, path: str, session: Dict[str, Any]):
        """Put a session file at the top of the list.

        Args:
            path: The session file.
            session: Its content (for the name and the variable file shown in the list).
        """
        path = os.path.abspath(path)
        key = os.path.normcase(path)
        connection = session.get("connection") or {}
        entry = {"path": path, "name": session.get("name") or os.path.basename(path).split(".")[0],
                 "elf_file": connection.get("elf_file", ""), "interface": connection.get("interface", ""),
                 "used_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self._entries = [entry] + [e for e in self._entries if os.path.normcase(e["path"]) != key]
        self._entries = self._entries[:MAX_RECENT]
        self._save()

    def remove(self, path: str):
        """Remove a session file from the list (the file itself is kept)."""
        key = os.path.normcase(os.path.abspath(path))
        self._entries = [e for e in self._entries if os.path.normcase(e["path"]) != key]
        self._save()

    def save_autosave(self, session: Dict[str, Any]):
        """Store the current session, restored at the next start."""
        os.makedirs(self.folder, exist_ok=True)
        with open(os.path.join(self.folder, AUTOSAVE_FILE), "w", encoding="utf-8") as f:
            json.dump(to_file(session, os.path.join(self.folder, AUTOSAVE_FILE)), f, indent=2)

    def load_autosave(self) -> Optional[Dict[str, Any]]:
        """Return the stored session of the last run, or None."""
        path = os.path.join(self.folder, AUTOSAVE_FILE)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        resolve_paths(data, None)
        return data
