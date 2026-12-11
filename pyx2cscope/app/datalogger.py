"""Data logger of the dashboard: writes target variables to a CSV file at a fixed sample period.

- The samples lie on a fixed time grid (``k * period`` after the start), so the time does not drift.
- If reading falls behind (slow interface, busy computer), the missed samples are skipped and counted
  instead of being written in a burst.
- New files start with a UTF-8 byte order mark, so Excel shows the header correctly; ``decimal=","``
  together with ``;`` as separator gives files for European Excel versions.
- Modes: ``overwrite`` the file, ``append`` to it (header only for a new or empty file), or ``new`` file
  per start (the start time is added to the name).
"""

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from pyx2cscope.app.device import Device, NotConnectedError, json_value

MIN_SAMPLE_MS = 10
MAX_SAMPLE_MS = 3_600_000
FLUSH_S = 0.25
PUBLISH_S = 1.0
LOG_MODES = ("overwrite", "append", "new")
SEPARATORS = {",": ",", ";": ";", "tab": "\t", "\t": "\t"}


@dataclass
class LoggerConfig:
    """Settings of one logger (from the props of a logger widget)."""

    file: str = ""
    sample_ms: float = 100.0
    mode: str = "new"
    separator: str = ","
    decimal: str = "."
    variables: List[Tuple[str, bool, str]] = field(default_factory=list)   # (name, sfr, column title)

    @classmethod
    def from_props(cls, props: Dict[str, Any], variables: List[Tuple[str, bool, str]]) -> "LoggerConfig":
        """Create the settings from widget props.

        Raises:
            ValueError: If a setting is invalid or no variable is given.
        """
        config = cls(file=str(props.get("file") or "").strip(), sample_ms=float(props.get("sample_ms") or 100),
                     mode=str(props.get("mode") or "new"), separator=str(props.get("separator") or ","),
                     decimal=str(props.get("decimal") or "."), variables=variables)
        if not config.file:
            raise ValueError("choose the CSV file of the logger")
        if not MIN_SAMPLE_MS <= config.sample_ms <= MAX_SAMPLE_MS:
            raise ValueError(f"sample period must be between {MIN_SAMPLE_MS} ms and {MAX_SAMPLE_MS} ms")
        if config.mode not in LOG_MODES:
            raise ValueError(f"mode must be one of {', '.join(LOG_MODES)}")
        if config.separator not in SEPARATORS:
            raise ValueError("separator must be ',', ';' or 'tab'")
        if config.decimal not in (".", ","):
            raise ValueError("decimal mark must be '.' or ','")
        if config.decimal == "," and SEPARATORS[config.separator] == ",":
            config.separator = ";"
        if not variables:
            raise ValueError("the logger has no variables")
        return config


def _target_file(path: str, mode: str) -> str:
    if mode != "new":
        return path
    base, ext = os.path.splitext(path)
    return f"{base}_{time.strftime('%Y%m%d_%H%M%S')}{ext or '.csv'}"


class DataLogger:
    """One running logger."""

    def __init__(self, device: Device, config: LoggerConfig, on_change: Callable[[], None]):
        """Create a stopped logger.

        Args:
            device: The target connection.
            config: File, period, format and variables.
            on_change: Called when the status changes (to publish it).
        """
        self.device = device
        self.config = config
        self._on_change = on_change
        self.path = ""
        self.samples = 0
        self.skipped = 0
        self.error = ""
        self.started: Optional[float] = None
        self._paused = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._active = False

    @property
    def running(self) -> bool:
        """True while the logger thread runs."""
        return self._active

    def status(self) -> Dict[str, Any]:
        """Return the state shown by the widget."""
        return {"running": self.running, "paused": self._paused.is_set(), "path": self.path,
                "samples": self.samples, "skipped": self.skipped, "error": self.error, "started": self.started}

    def start(self):
        """Open the file and start logging.

        Raises:
            OSError: If the file cannot be written.
        """
        self.path = _target_file(self.config.file, self.config.mode)
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        append = self.config.mode == "append"
        new_file = not append or not os.path.isfile(self.path) or os.path.getsize(self.path) == 0
        # utf-8-sig writes the byte order mark Excel needs; not in the middle of an appended file
        handle = open(self.path, "a" if append else "w", encoding="utf-8-sig" if new_file else "utf-8",  # noqa: SIM115
                      newline="")
        if new_file:
            sep = SEPARATORS[self.config.separator]
            handle.write(sep.join(["timestamp", "elapsed_s", *[v[2] for v in self.config.variables]]) + "\r\n")
        self.samples = self.skipped = 0
        self.error = ""
        self.started = time.time()
        self._stop.clear()
        self._paused.clear()
        self._active = True
        self._thread = threading.Thread(target=self._run, args=(handle,), name="pyx2cscope-logger", daemon=True)
        self._thread.start()
        self._on_change()

    def stop(self):
        """Stop logging and close the file."""
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self._on_change()

    def pause(self, paused: bool):
        """Pause or resume; the time grid continues, paused samples are not written."""
        if paused:
            self._paused.set()
        else:
            self._paused.clear()
        self._on_change()

    def _format(self, value: Any) -> str:
        if value is None:
            return ""
        if isinstance(value, list):
            return " ".join(self._format(v) for v in value)
        if isinstance(value, bool):
            return str(int(value))
        text = repr(value) if isinstance(value, float) else str(value)
        return text.replace(".", ",") if self.config.decimal == "," and isinstance(value, float) else text

    def _write_sample(self, handle, sep: str, elapsed_s: float):
        values = [self._format(json_value(self.device.read(name, sfr))) for name, sfr, _ in self.config.variables]
        now = time.time()
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"
        elapsed = f"{elapsed_s:.6f}".rstrip("0").rstrip(".") or "0"
        if self.config.decimal == ",":
            elapsed = elapsed.replace(".", ",")
        handle.write(sep.join([stamp, elapsed, *values]) + "\r\n")
        self.samples += 1

    def _run(self, handle):
        sep = SEPARATORS[self.config.separator]
        period = self.config.sample_ms / 1000.0
        t0 = time.monotonic()
        k = 0
        last_flush = last_publish = t0
        try:
            while not self._stop.is_set():
                target = t0 + k * period
                wait = target - time.monotonic()
                if wait > 0 and self._stop.wait(wait):
                    break
                now = time.monotonic()
                behind = int((now - target) / period)
                if behind > 0:                       # fell behind: skip the missed samples, keep the grid
                    self.skipped += behind
                    k += behind
                    target = t0 + k * period
                if not self._paused.is_set():
                    self._write_sample(handle, sep, k * period)
                k += 1
                if now - last_flush >= FLUSH_S:
                    handle.flush()
                    last_flush = now
                if now - last_publish >= PUBLISH_S:
                    last_publish = now
                    self._on_change()
        except NotConnectedError:
            self.error = "stopped: the target was disconnected"
        except Exception as e:  # noqa: BLE001 - shown in the widget
            logging.exception("data logger failed")
            self.error = f"stopped: {e}"
        finally:
            try:
                handle.close()
            except OSError as e:
                self.error = self.error or f"could not close the file: {e}"
            self._stop.set()
            self._active = False
            self._on_change()
