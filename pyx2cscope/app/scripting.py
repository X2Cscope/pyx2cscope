"""Runs user scripts in the Script view of the app (see AGENTS.md, "Writing scripts that use X2CScope").

The script runs with ``exec()`` in a worker thread and gets the globals ``x2cscope`` (the app's live
instance or None), ``stop_requested``, ``__name__ == "__main__"`` and ``__file__``. Its ``print()`` output
goes to the clients (topic ``script_output``); output of other threads is not affected.
"""

import io
import logging
import os
import sys
import threading
import time
import traceback
from typing import Dict, Optional

from pyx2cscope.app.device import Device

OUTPUT_FLUSH_S = 0.1
MAX_OUTPUT_CHUNK = 64 * 1024
MAX_HISTORY = 200_000


class _ThreadOutput(io.TextIOBase):
    """Replacement of sys.stdout/sys.stderr that sends the output of registered threads elsewhere."""

    def __init__(self, original):
        self.original = original
        self.targets: Dict[int, "ScriptRunner"] = {}

    def write(self, text):
        runner = self.targets.get(threading.get_ident())
        if runner is not None:
            runner.output(text)
            return len(text)
        return self.original.write(text) if self.original else len(text)

    def flush(self):
        if self.original:
            self.original.flush()

    @property
    def encoding(self):
        return getattr(self.original, "encoding", "utf-8")

    def isatty(self):
        return False


_install_lock = threading.Lock()


def _install() -> tuple:
    with _install_lock:
        if not isinstance(sys.stdout, _ThreadOutput):
            sys.stdout = _ThreadOutput(sys.stdout)
        if not isinstance(sys.stderr, _ThreadOutput):
            sys.stderr = _ThreadOutput(sys.stderr)
    return sys.stdout, sys.stderr


class ScriptRunner:
    """One script at a time: run, stop, output."""

    def __init__(self, device: Device):
        """Create an idle runner.

        Args:
            device: The target connection; its X2CScope instance is injected as ``x2cscope``.
        """
        self.device = device
        self.running = False
        self.path: Optional[str] = None
        self.exit_code: Optional[int] = None
        self._stop_requested = False
        self._thread: Optional[threading.Thread] = None
        self._buffer = []
        self._buffer_lock = threading.Lock()
        self._last_flush = 0.0
        self.history = ""            # output of the last runs, sent to clients that connect later

    def status(self):
        """Return the runner state."""
        return {"running": self.running, "path": self.path, "exit_code": self.exit_code}

    def output(self, text: str):
        """Collect script output and send it in chunks.

        Args:
            text: Text written by the script.
        """
        with self._buffer_lock:
            self._buffer.append(text)
        if time.monotonic() - self._last_flush >= OUTPUT_FLUSH_S:
            self._flush()

    def _flush(self):
        with self._buffer_lock:
            text = "".join(self._buffer)
            self._buffer = []
        self._last_flush = time.monotonic()
        self.history = (self.history + text)[-MAX_HISTORY:]
        while text:
            self.device.bus.publish("script_output", {"text": text[:MAX_OUTPUT_CHUNK]})
            text = text[MAX_OUTPUT_CHUNK:]

    def run(self, source: str, path: str):
        """Start a script.

        Args:
            source: The Python source.
            path: The script file (``__file__``); output files are relative to it.

        Raises:
            RuntimeError: If a script is already running.
            SyntaxError: If the script does not compile.
        """
        if self.running:
            raise RuntimeError("a script is already running")
        code = compile(source, path, "exec")
        self.running = True
        self.path = path
        self.exit_code = None
        self.history = ""
        self._stop_requested = False
        self._thread = threading.Thread(target=self._execute, args=(code, path), name="pyx2cscope-script",
                                        daemon=True)
        self._thread.start()
        self.device.bus.publish("script_state", self.status())

    def stop(self):
        """Ask the script to stop: ``stop_requested()`` returns True from now on."""
        if self.running and not self._stop_requested:
            self._stop_requested = True
            self.output("\n[Stop requested - waiting for the script to check stop_requested()]\n")
            self._flush()

    def wait(self, timeout: Optional[float] = None) -> bool:
        """Wait until the script ends.

        Args:
            timeout: Seconds, None waits forever.

        Returns:
            bool: True if no script is running anymore.
        """
        if self._thread:
            self._thread.join(timeout)
        return not self.running

    def _execute(self, code, path: str):
        stdout, stderr = _install()
        ident = threading.get_ident()
        stdout.targets[ident] = self
        stderr.targets[ident] = self
        namespace = {
            "__name__": "__main__", "__file__": path, "__builtins__": __builtins__,
            "x2cscope": self.device.x2cscope, "stop_requested": lambda: self._stop_requested,
        }
        exit_code = 0
        old_cwd_path = list(sys.path)
        script_dir = os.path.dirname(os.path.abspath(path))
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        try:
            exec(code, namespace)  # noqa: S102 - running user scripts is the purpose of the Scripting view
        except SystemExit as e:
            if isinstance(e.code, int) or e.code is None:
                exit_code = e.code or 0
            else:
                print(e.code)
                exit_code = 1
        except BaseException:  # noqa: BLE001 - show every error in the output
            traceback.print_exc()
            exit_code = 1
        finally:
            sys.path[:] = old_cwd_path
            stdout.targets.pop(ident, None)
            stderr.targets.pop(ident, None)
            self.output(f"\n[Script finished with exit code {exit_code}]\n")
            self._flush()
            self.exit_code = exit_code
            self.running = False
            logging.info("script %s finished with %s", path, exit_code)
            self.device.bus.publish("script_state", self.status())
