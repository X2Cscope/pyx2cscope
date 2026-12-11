"""File access of the application. The backend opens and saves every file; the browser only shows paths.

- Desktop (pywebview): native file dialogs, any path on this computer.
- Remote (browser): a built-in file browser limited to configured root folders on the machine that runs
  pyX2Cscope; uploads copy a file from the client into the upload folder (inside a root).
"""

import os
import re
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from pyx2cscope.app.auth import request_is_local

DialogFunction = Callable[[str, Sequence[str], Optional[str], Optional[str]], Optional[str]]
FILE_KINDS = {
    "elf": ["ELF/YML/PKL files (*.elf;*.yml;*.yaml;*.pkl)", "All files (*.*)"],
    "session": ["Sessions and configuration files (*.json)", "All files (*.*)"],
    "script": ["Python scripts (*.py)", "All files (*.*)"],
    "dashboard": ["Dashboards (*.x2cd.json;*.json)", "All files (*.*)"],
    "csv": ["CSV files (*.csv)", "All files (*.*)"],
    "matlab": ["MATLAB scripts (*.m)", "All files (*.*)"],
    "hex": ["Firmware images (*.hex;*.elf)", "All files (*.*)"],
    "program": ["Programs (*.exe;*.cmd;*.bat;*.sh)", "All files (*.*)"],
    "any": ["All files (*.*)"],
}
UPLOAD_DIR_NAME = "pyx2cscope_uploads"
MAX_UPLOAD_BYTES = 256 * 1024 * 1024
SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


def extensions(kind: str) -> List[str]:
    """Return the file extensions of a kind, e.g. ``[".elf", ".yml", ...]`` (empty: every file).

    Args:
        kind: One of ``FILE_KINDS``.
    """
    first = FILE_KINDS.get(kind, FILE_KINDS["any"])[0]
    found = re.findall(r"\*(\.[\w.]+)", first)
    return [e.lower() for e in found if e != ".*"]


class FileAccess:
    """Which files the clients may use, and how they choose them."""

    def __init__(self, desktop: bool, roots: Optional[Sequence[str]] = None):
        """Create the file access rules.

        Args:
            desktop: True for the desktop window (native dialogs, no restriction).
            roots: Folders the remote file browser may show (default: the home folder and the working folder).
        """
        self.desktop = desktop
        roots = roots or [str(Path.home()), os.getcwd()]
        self.roots: List[Path] = []
        for root in roots:
            path = Path(root).expanduser().resolve()
            if path.is_dir() and path not in self.roots:
                self.roots.append(path)
        self.dialog: Optional[DialogFunction] = None

    @property
    def unrestricted(self) -> bool:
        """True for requests of the desktop window's computer: native dialogs and every path.

        Other computers (external access) only get the shared folders, also in desktop mode.
        """
        return self.desktop and request_is_local()

    def share_folder_of(self, path: str):
        """Share the folder of a file given on the command line (the user chose it at the console).

        Args:
            path: A file, e.g. the ELF file of ``-e`` or the session of ``--session``.
        """
        folder = Path(path).expanduser().resolve().parent
        if folder.is_dir() and not self.allowed(str(folder)):
            self.roots.append(folder)

    @property
    def upload_dir(self) -> Path:
        """Folder for uploaded files (inside the first root)."""
        return (self.roots[0] if self.roots else Path.cwd()) / UPLOAD_DIR_NAME

    def allowed(self, path: str) -> bool:
        """True if a client may use this path.

        Args:
            path: A file or folder path.
        """
        if self.unrestricted:
            return True
        try:
            resolved = Path(path).expanduser().resolve()
        except (OSError, RuntimeError):
            return False
        return any(resolved == root or root in resolved.parents for root in self.roots)

    def check(self, path: str) -> str:
        """Return the absolute path if allowed.

        Args:
            path: A file or folder path.

        Raises:
            PermissionError: If the path is outside the allowed folders.
        """
        if not path:
            raise FileNotFoundError("no path given")
        if not self.allowed(path):
            raise PermissionError(f"{path} is outside the folders this server shares")
        return str(Path(path).expanduser().resolve())

    def list_dir(self, path: Optional[str], kind: str = "any") -> Dict:
        """List a folder for the built-in file browser.

        Args:
            path: The folder; None lists the roots.
            kind: Show only files of this kind (folders are always shown).

        Returns:
            Dict: ``{"path", "parent", "entries": [{"name", "path", "dir", "size", "mtime"}]}``.
        """
        if not path:
            return {"path": "", "parent": None,
                    "entries": [{"name": str(r), "path": str(r), "dir": True, "size": 0, "mtime": 0} for r in self.roots]}
        folder = Path(self.check(path))
        if not folder.is_dir():
            raise NotADirectoryError(str(folder))
        exts = extensions(kind)
        entries = []
        try:
            children = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            children = []
        for child in children:
            if child.name.startswith("."):
                continue
            try:
                is_dir = child.is_dir()
                if not is_dir and exts and not any(child.name.lower().endswith(e) for e in exts):
                    continue
                stat = child.stat()
            except OSError:
                continue
            entries.append({"name": child.name, "path": str(child), "dir": is_dir,
                            "size": 0 if is_dir else stat.st_size, "mtime": stat.st_mtime})
        parent = folder.parent if folder.parent != folder and self.allowed(str(folder.parent)) else None
        return {"path": str(folder), "parent": str(parent) if parent else "", "entries": entries}

    def save_upload(self, filename: str, data: bytes) -> str:
        """Store an uploaded file in the upload folder.

        Args:
            filename: The name given by the browser (only the base name is used).
            data: The file content.

        Returns:
            str: The path of the stored file.

        Raises:
            ValueError: If the file is too large or has no name.
        """
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("file too large")
        name = SAFE_NAME.sub("_", os.path.basename(filename or "")).strip() or "upload"
        if name in (".", ".."):
            raise ValueError("invalid file name")
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        target = self.upload_dir / name
        target.write_bytes(data)
        return str(target)

    def choose(self, mode: str, kind: str, directory: Optional[str] = None,
               filename: Optional[str] = None) -> Optional[str]:
        """Show the native file dialog (desktop only).

        Args:
            mode: ``"open"`` or ``"save"``.
            kind: One of ``FILE_KINDS``.
            directory: Folder to start in.
            filename: Proposed file name when saving.

        Returns:
            Optional[str]: The chosen path, None if cancelled.

        Raises:
            RuntimeError: If no native dialog is available (remote mode).
        """
        if not self.unrestricted or self.dialog is None:
            raise RuntimeError("no native file dialog, use the file browser")
        return self.dialog(mode, FILE_KINDS.get(kind, FILE_KINDS["any"]), directory, filename)
