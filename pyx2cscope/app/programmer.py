"""Program the firmware (HEX file) into the target with the MPLAB CLI or the MPLAB IPE command line.

pyX2Cscope does not talk to the programmer itself; it runs one of these tools and shows its output:

- **MPLAB CLI** (``mplab target program``, npm package ``@mplab/cli``): lists the connected programmers and
  installs the packs it needs.
- **MPLAB IPE** (``ipecmd``, installed with MPLAB X): used when the MPLAB CLI is not installed.

The device, the programmer and the HEX file are part of the session (section ``program``). They are taken
from the firmware project when the session has none: ``.vscode/<project>.mplab.json`` of the MPLAB extension
for VS Code, or ``nbproject/configurations.xml`` of an MPLAB X project.

Programming erases the device. The web layer allows it only for the computer that runs pyX2Cscope.
"""

import glob
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from xml.etree import ElementTree

from pyx2cscope.app.events import EventBus

SETTINGS_FILE = "app_programmer.json"
LIST_TIMEOUT_S = 180.0
MAX_OUTPUT_CHARS = 200_000
PROJECT_SEARCH_DEPTH = 6
IMAGE_SUFFIXES = (".hex", ".elf")
BACKENDS = ("auto", "mplab", "ipecmd")
MIN_SUPPLY_V = 1.8
MAX_SUPPLY_V = 5.5
# device, tool and serial number go to the command line: only these characters are accepted
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")
# characters cmd.exe would interpret in the arguments of mplab.cmd / ipecmd.bat
UNSAFE_FOR_CMD = set('"&|<>^%!\r\n')
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# tool ids of the MPLAB CLI (and MPLAB X) -> tool names of ipecmd (-TP...)
IPE_TOOLS = {
    "pickit3": "PK3", "pickit4": "PK4", "pickit5": "PK5", "pickitbasic": "PKBASIC",
    "icd3": "ICD3", "icd4": "ICD4", "icd5": "ICD5", "ice4": "ICE4", "realice": "RICE",
    "snap": "SNAP", "pkob": "PKOB", "pkob4": "PKOB4", "pkob4hybrid": "PKOB4", "j32": "J32",
}
# tool ids of MPLAB X (configurations.xml, after removing "hybrid"/"tool") that the MPLAB CLI names differently
MPLABX_TOOL_IDS = {"pk3": "pickit3", "pk4": "pickit4", "pk5": "pickit5", "pkobskde": "pkob4", "nedbg": "pkobnano",
                   "pkoba": "pkob4"}
NOT_PROGRAMMERS = {"noid", "simulator", "sim", ""}


@dataclass
class ProgramSettings:
    """What to program with which programmer (stored in the session)."""

    hex_file: str = ""
    device: str = ""
    tool: str = ""              # tool id of the MPLAB CLI, e.g. pkob4, pickit5, icd5
    serial: str = ""            # serial number of the programmer; empty: the only one connected
    supply_power: bool = False  # power the target from the programmer
    supply_voltage: float = 0.0  # volts with ipecmd; 0: the default voltage of the device (always with the MPLAB CLI)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "ProgramSettings":
        """Create settings from a dict, ignoring unknown keys.

        Raises:
            ValueError: If the supply voltage is not 0 (default) or between 1.8 V and 5.5 V.
        """
        data = data or {}
        values = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        settings = cls(**values)
        settings.supply_power = bool(settings.supply_power)
        settings.supply_voltage = round(float(settings.supply_voltage or 0.0), 2)
        if settings.supply_voltage and not MIN_SUPPLY_V <= settings.supply_voltage <= MAX_SUPPLY_V:
            raise ValueError(f"supply voltage must be between {MIN_SUPPLY_V} V and {MAX_SUPPLY_V} V (0: device default)")
        for key in ("hex_file", "device", "tool", "serial"):
            setattr(settings, key, str(getattr(settings, key) or "").strip())
        return settings

    def to_dict(self) -> Dict[str, Any]:
        """Return the settings as a dict."""
        return asdict(self)


# ---------------------------------------------------------------------- finding the tools

def _version_key(path: str) -> tuple:
    match = re.search(r"[\\/]v(\d[^\\/]*)[\\/]", path)
    return tuple(int(n) for n in re.findall(r"\d+", match.group(1))) if match else ()


def find_mplab_cli() -> str:
    """Return the MPLAB CLI executable on the PATH, or an empty string."""
    return shutil.which("mplab") or ""


def find_ipecmd() -> str:
    """Return ``ipecmd`` of the newest MPLAB X installation, or an empty string."""
    if os.name == "nt":
        bases = [os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")]
        patterns = [os.path.join(b, "Microchip", "MPLABX", "v*", "mplab_platform", "mplab_ipe", "ipecmd.exe")
                    for b in bases if b]
    else:
        patterns = [os.path.join(b, "v*", "mplab_platform", "mplab_ipe", "ipecmd.sh")
                    for b in ("/opt/microchip/mplabx", "/Applications/microchip/mplabx")]
    found = [p for pattern in patterns for p in glob.glob(pattern)]
    found.sort(key=_version_key, reverse=True)
    return found[0] if found else (shutil.which("ipecmd") or "")


def ipe_part(device: str) -> str:
    """Return the part name ipecmd expects: without the ``PIC``/``dsPIC`` prefix (``dsPIC33CK256MP508`` -> ``33CK256MP508``)."""
    return re.sub(r"^(ds)?pic", "", device, flags=re.IGNORECASE)


# ---------------------------------------------------------------------- defaults from the firmware project

def _load_jsonc(path: Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    return json.loads(text)


def _tool_id(name: str) -> str:
    """Return the MPLAB CLI tool id of a tool name such as ``Curiosity/Starter Kits (PKOB4)`` or ``pkob4hybrid``."""
    name = (name or "").strip()
    match = re.search(r"\(([^)]+)\)\s*$", name)
    tool = (match.group(1) if match else name).lower().replace(" ", "").replace("-", "")
    tool = re.sub(r"(hybrid|tool)$", "", re.sub(r"(hybrid|tool)$", "", tool))   # pk4hybrid, nedbgtool
    tool = MPLABX_TOOL_IDS.get(tool, tool)
    return tool if SAFE_NAME.match(tool or "-") and tool not in NOT_PROGRAMMERS else ""


def _hex_for(elf: Path) -> str:
    candidate = elf.with_suffix(".hex")
    return str(candidate) if candidate.is_file() else ""


def _from_vscode(elf: Path, folder: Path) -> Optional[Dict[str, str]]:
    for project_file in sorted((folder / ".vscode").glob("*.mplab.json")):
        try:
            project = _load_jsonc(project_file)
        except (OSError, ValueError):
            continue
        configs = project.get("configurations") or []
        chosen = None
        for config in configs:
            image = config.get("imagePath")
            if image and os.path.normcase(os.path.abspath(folder / image)) == os.path.normcase(str(elf)):
                chosen = config
                break
        chosen = chosen or (configs[0] if configs else None)
        if chosen:
            return {"device": str(chosen.get("device") or ""), "tool": _tool_id(str(chosen.get("tool") or "")),
                    "source": str(project_file)}
    return None


def _from_mplabx(elf: Path, folder: Path) -> Optional[Dict[str, str]]:
    """Device and tool of the MPLAB X configuration that built the ELF (``dist/<configuration>/...``)."""
    xml = folder / "nbproject" / "configurations.xml"
    try:
        root = ElementTree.parse(xml).getroot()
    except (OSError, ElementTree.ParseError):
        return None
    parts = [p.lower() for p in elf.parts]
    wanted = parts[parts.index("dist") + 1] if "dist" in parts[:-1] else ""
    confs = root.findall("./confs/conf") or root.findall(".//conf")
    chosen = next((c for c in confs if (c.get("name") or "").lower() == wanted), confs[0] if confs else None)
    if chosen is None:
        return None
    device = (chosen.findtext("./toolsSet/targetDevice") or "").strip()
    if not device:
        return None
    tool = (chosen.findtext("./toolsSet/platformTool") or "").strip()
    return {"device": device, "tool": _tool_id(tool), "source": str(xml)}


def project_defaults(elf_file: str) -> Dict[str, str]:
    """Find device, programmer and HEX file of the firmware project an ELF file belongs to.

    Args:
        elf_file: The variable file of the session.

    Returns:
        Dict[str, str]: ``hex_file``, ``device``, ``tool`` and ``source`` (the project file); empty strings if
        nothing is found.
    """
    result = {"hex_file": "", "device": "", "tool": "", "source": ""}
    if not elf_file:
        return result
    elf = Path(os.path.abspath(elf_file))
    result["hex_file"] = _hex_for(elf)
    for folder in list(elf.parents)[:PROJECT_SEARCH_DEPTH]:
        # VS Code project, else MPLAB X project (any folder with nbproject/, not only "*.X")
        found = _from_vscode(elf, folder) or _from_mplabx(elf, folder)
        if found:
            result.update(found)
            break
    return result


# ---------------------------------------------------------------------- running the programmer

def _check_args(args: List[str]):
    if os.path.splitext(args[0])[1].lower() in (".cmd", ".bat"):
        for arg in args[1:]:
            if UNSAFE_FOR_CMD & set(arg):
                raise ValueError(f"not allowed in a path or name here: {arg!r} (characters \" & | < > ^ % !)")


def _kill_tree(process: subprocess.Popen):
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
        else:
            os.killpg(process.pid, 9)
    except OSError:
        process.kill()


def _popen(args: List[str], cwd: Optional[str] = None) -> subprocess.Popen:
    _check_args(args)
    kwargs: Dict[str, Any] = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL,
                              "cwd": cwd, "text": True, "encoding": "utf-8", "errors": "replace", "bufsize": 1}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(args, **kwargs)


class Programmer:
    """Runs one programming job at a time and publishes ``program_state`` and ``program_output``."""

    def __init__(self, bus: EventBus, config_folder: str):
        """Create the programmer.

        Args:
            bus: Where state and output are published.
            config_folder: Where the paths of the tools are stored.
        """
        self.bus = bus
        self._file = os.path.join(config_folder, SETTINGS_FILE)
        self.paths = {"backend": "auto", "mplab": "", "ipecmd": ""}
        self.paths.update(self._load())
        self.state: Dict[str, Any] = {"running": False, "ok": None, "exit_code": None, "backend": "",
                                      "message": "", "started": None, "finished": None}
        self.output = ""
        self._process: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ configuration

    def _load(self) -> Dict[str, str]:
        try:
            with open(self._file, encoding="utf-8") as f:
                data = json.load(f)
            return {k: str(v) for k, v in data.items() if k in ("backend", "mplab", "ipecmd")}
        except (OSError, ValueError):
            return {}

    def set_paths(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        """Change the backend choice and the tool paths (empty path: find it automatically).

        Raises:
            ValueError: For an unknown backend or a path that is not a file.
        """
        for key in ("backend", "mplab", "ipecmd"):
            if key not in changes or changes[key] is None:
                continue
            value = str(changes[key]).strip()
            if key == "backend" and value not in BACKENDS:
                raise ValueError(f"backend must be one of {', '.join(BACKENDS)}")
            if key != "backend" and value and not os.path.isfile(value):
                raise ValueError(f"not a file: {value}")
            self.paths[key] = value
        os.makedirs(os.path.dirname(self._file), exist_ok=True)
        with open(self._file, "w", encoding="utf-8") as f:
            json.dump(self.paths, f, indent=2)
        return self.tools()

    def tools(self) -> Dict[str, Any]:
        """Return the chosen backend and the programmer tools found (paths, empty if not found)."""
        mplab = self.paths["mplab"] or find_mplab_cli()
        ipecmd = self.paths["ipecmd"] or find_ipecmd()
        choice = self.paths["backend"]
        found = {"mplab": mplab, "ipecmd": ipecmd}
        active = next((n for n in (("mplab", "ipecmd") if choice == "auto" else (choice,)) if found[n]), "")
        return {"backend": choice, "active": active, "mplab": mplab, "ipecmd": ipecmd,
                "mplab_configured": self.paths["mplab"], "ipecmd_configured": self.paths["ipecmd"],
                "available": bool(mplab or ipecmd)}

    def _backend(self) -> tuple:
        tools = self.tools()
        choice = tools["backend"]
        for name in (("mplab", "ipecmd") if choice == "auto" else (choice,)):
            if tools[name]:
                return name, tools[name]
        wanted = "the MPLAB CLI (npm install -g @mplab/cli) or MPLAB X (ipecmd)" if choice == "auto" else choice
        raise RuntimeError(f"no programmer tool found: install {wanted}, or set its path in Settings")

    # ------------------------------------------------------------------ connected programmers

    def list_connected(self) -> List[Dict[str, str]]:
        """Return the connected programmers (``name``, ``id``, ``serial``); needs the MPLAB CLI.

        Raises:
            RuntimeError: If the MPLAB CLI is missing or fails.
        """
        mplab = self.tools()["mplab"]
        if not mplab:
            raise RuntimeError("listing the programmers needs the MPLAB CLI (npm install -g @mplab/cli); "
                               "with ipecmd, enter the tool and its serial number")
        args = [mplab, "target", "list", "--output", "json"]
        _check_args(args)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=LIST_TIMEOUT_S, creationflags=flags, stdin=subprocess.DEVNULL, check=False)
        text = result.stdout or ""
        start = text.find("[")
        if start < 0:
            if "No connected tools" in text + (result.stderr or ""):
                return []
            raise RuntimeError(ANSI.sub("", (result.stderr or text).strip()) or "mplab target list failed")
        try:
            tools = json.loads(text[start:text.rfind("]") + 1])
        except ValueError as e:
            raise RuntimeError(f"unexpected output of mplab target list: {e}") from e
        return [{"name": str(t.get("name", "")), "id": str(t.get("id", "")), "serial": str(t.get("serial", ""))}
                for t in tools if isinstance(t, dict)]

    # ------------------------------------------------------------------ programming

    def command(self, settings: ProgramSettings) -> tuple:
        """Return ``(backend, args)`` of the command that programs ``settings``.

        Raises:
            ValueError: If a setting is missing or invalid.
            RuntimeError: If no programmer tool is found.
        """
        if not settings.hex_file or not os.path.isfile(settings.hex_file):
            raise ValueError(f"HEX file not found: {settings.hex_file or '(none chosen)'}")
        if os.path.splitext(settings.hex_file)[1].lower() not in IMAGE_SUFFIXES:
            raise ValueError("choose a .hex file (or .elf for the MPLAB CLI)")
        for key, label in (("device", "device"), ("tool", "programmer")):
            if not SAFE_NAME.match(getattr(settings, key) or "-") or not getattr(settings, key):
                raise ValueError(f"choose the {label}")
        if settings.serial and not SAFE_NAME.match(settings.serial):
            raise ValueError(f"invalid serial number: {settings.serial}")
        backend, exe = self._backend()
        image = os.path.abspath(settings.hex_file)
        if backend == "mplab":
            args = [exe, "target", "program", "--device", settings.device, "--tool", settings.tool, "--image", image]
            if settings.serial:
                args += ["--serial", settings.serial]
            if settings.supply_power:
                args.append("--supply-power")   # the MPLAB CLI has no voltage option: device default
        else:
            if not image.lower().endswith(".hex"):
                raise ValueError("ipecmd programs .hex files only")
            tool = IPE_TOOLS.get(settings.tool.lower(), settings.tool.upper())
            args = [exe, f"-TP{tool}", f"-P{ipe_part(settings.device)}", f"-F{image}", "-M", "-OL"]
            if settings.serial:
                args.append(f"-TS{settings.serial}")
            if settings.supply_power:
                args.append(f"-W{settings.supply_voltage:g}" if settings.supply_voltage else "-W")
        return backend, args

    @property
    def running(self) -> bool:
        """True while a programming job runs."""
        return bool(self._thread and self._thread.is_alive())

    def start(self, settings: ProgramSettings, before: Optional[Callable[[], None]] = None,
              after: Optional[Callable[[bool], Optional[str]]] = None, work_dir: Optional[str] = None):
        """Program in a thread.

        Args:
            settings: HEX file, device and programmer.
            before: Called in the thread before programming (closes the target connection).
            after: Called with the result; may return a message shown with the result (e.g. the reconnect).
            work_dir: Working folder of the tool (ipecmd writes log files there).

        Raises:
            RuntimeError: If a job runs already or no tool is found.
            ValueError: If the settings are incomplete.
        """
        with self._lock:
            if self.running:
                raise RuntimeError("programming is already running")
            backend, args = self.command(settings)
            self._cancel.clear()
            self.output = ""
            self.state = {"running": True, "ok": None, "exit_code": None, "backend": backend,
                          "message": "starting", "started": time.time(), "finished": None,
                          "device": settings.device, "tool": settings.tool, "serial": settings.serial,
                          "hex_file": settings.hex_file}
            self._publish_state()
            self.bus.publish("program_output", {"text": "", "replace": True})
            self._thread = threading.Thread(target=self._run, args=(args, before, after, work_dir),
                                            name="pyx2cscope-program", daemon=True)
            self._thread.start()

    def cancel(self):
        """Stop the running job (kills the programmer tool)."""
        self._cancel.set()
        process = self._process
        if process:
            _kill_tree(process)

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Wait for the job; True if it finished."""
        thread = self._thread
        if thread:
            thread.join(timeout)
        return not self.running

    def _emit(self, text: str):
        text = ANSI.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
        self.output = (self.output + text)[-MAX_OUTPUT_CHARS:]
        self.bus.publish("program_output", {"text": text})

    def _publish_state(self):
        self.bus.publish("program_state", dict(self.state))

    def _run(self, args: List[str], before, after, work_dir):
        ok, code, message = False, None, ""
        try:
            if before:
                self.state["message"] = "closing the connection"
                self._publish_state()
                before()
            if self._cancel.is_set():
                raise InterruptedError
            self.state["message"] = "programming"
            self._publish_state()
            self._emit("> " + " ".join(f'"{a}"' if " " in a else a for a in args) + "\n")
            self._process = _popen(args, cwd=work_dir)
            for line in self._process.stdout:
                self._emit(line)
            code = self._process.wait()
            ok = code == 0 and not self._cancel.is_set()
            message = "programmed" if ok else ("cancelled" if self._cancel.is_set() else f"failed (exit code {code})")
        except InterruptedError:
            message = "cancelled"
        except Exception as e:  # noqa: BLE001 - shown in the GUI
            logging.exception("programming failed")
            message = f"failed: {e}"
            self._emit(f"\n{message}\n")
        finally:
            self._process = None
        self.state.update(ok=ok, exit_code=code, message=message)
        if after:
            try:
                extra = after(ok)
                if extra:
                    self.state["message"] = f"{message}; {extra}"
            except Exception as e:  # noqa: BLE001 - e.g. reconnect failed
                self.state["message"] = f"{message}; reconnect failed: {e}"
        self.state.update(running=False, finished=time.time())
        self._publish_state()

    def status(self) -> Dict[str, Any]:
        """Return the state of the last job."""
        return dict(self.state)
