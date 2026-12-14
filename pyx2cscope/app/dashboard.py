"""Dashboard: widgets on target variables, with the write safety in the backend.

- Writes are only accepted while the dashboard is **armed** ("Read/write" in the GUI, the default; disarmed is
  "Read only", which the user can switch on to protect the target).
- Every widget can have limits (min/max); values outside are rejected, not clamped.
- Writes can be **ramped**: the value moves to the target at ``ramp_rate`` units per second.
- **Restore** writes back every value changed since arming (or since the dashboard was opened).

The widget values are polled in their own thread (topic ``dashboard_values``), independent of the watch list.

A widget is bound to one variable (``name``/``sfr``), to several (``vars``: multi-trend, X-Y plot, data
logger), or to none (text, group, picture, scope plot, scope control). ``props`` holds the settings of its
type (thresholds, colours, style, ...); the frontend defines them, the backend only checks the size.
The layout is a 12-column grid, or a free canvas in pixels (``layout``, ``canvas``).
"""

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional

from pyx2cscope.app.datalogger import DataLogger, LoggerConfig
from pyx2cscope.app.device import Device, NotConnectedError, json_value

DASHBOARD_FORMAT = "pyx2cscope-dashboard"
DASHBOARD_VERSION = 2
DASHBOARD_SUFFIX = ".x2cd.json"
RAMP_STEP_S = 0.05
DEFAULT_POLL_S = 0.1
MIN_POLL_S = 0.02
MAX_POLL_S = 10.0
MAX_WIDGETS = 400
MAX_VARS = 32
MAX_PROPS_BYTES = 4 * 1024 * 1024        # an embedded SVG picture
LAYOUTS = ("grid", "free")
DEFAULT_CANVAS = {"width": 1280, "height": 800, "snap": 10}
# kinds bound to one variable (auto: from the variable type)
VALUE_KINDS = ("auto", "bool", "enum", "bits", "int", "float", "array", "gauge", "trend", "label",
               "numeric", "led", "bar", "knob", "button")
# kinds bound to the variables in ``vars``
MULTI_KINDS = ("multitrend", "xy", "logger")
# kinds without a variable
STATIC_KINDS = ("text", "group", "picture", "scope", "scopectl", "script", "restore")
WIDGET_KINDS = VALUE_KINDS + MULTI_KINDS + STATIC_KINDS
# file paths in the props of a widget kind; a relative path in a dashboard file is relative to that file
PATH_PROPS = {"script": "path", "logger": "file"}


def resolve_widget_paths(data: Dict[str, Any], folder: str):
    """Make the relative file paths of the widgets (script, data logger file) absolute, in place.

    Args:
        data: A dashboard as read from its file.
        folder: The folder of the dashboard file.
    """
    for item in data.get("widgets") or []:
        key = PATH_PROPS.get(item.get("kind")) if isinstance(item, dict) else None
        props = item.get("props") if key else None
        path = props.get(key) if isinstance(props, dict) else None
        if isinstance(path, str) and path.strip() and not os.path.isabs(os.path.expanduser(path.strip())):
            props[key] = os.path.normpath(os.path.join(folder, path.strip()))


class NotArmedError(RuntimeError):
    """Raised when a dashboard write is attempted while disarmed."""


@dataclass
class Widget:
    """One dashboard tile."""

    name: str = ""
    sfr: bool = False
    kind: str = "auto"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    label: str = ""
    unit: str = ""
    x: int = 0
    y: int = 0
    w: int = 2
    h: int = 2
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    step: Optional[float] = None
    ramp_rate: float = 0.0
    writable: bool = True
    vars: List[Dict[str, Any]] = field(default_factory=list)     # [{"name", "sfr", "label", "color"}]
    props: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Widget":
        """Create a widget from a dict, ignoring unknown keys."""
        widget = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        widget.vars = [{"name": str(v.get("name", "")), "sfr": bool(v.get("sfr")), "label": str(v.get("label") or ""),
                        "color": str(v.get("color") or "")}
                       for v in (widget.vars or []) if isinstance(v, dict) and v.get("name")]
        widget.props = dict(widget.props or {}) if isinstance(widget.props, dict) else {}
        return widget

    def scaling(self) -> tuple:
        """``(gain, offset)`` of the widget: shown value = raw value · gain + offset (gain 0 counts as 1)."""
        try:
            gain = float(self.props.get("gain", 1.0) or 1.0)
            offset = float(self.props.get("offset", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 1.0, 0.0
        return gain, offset

    def variables(self) -> List[tuple]:
        """Return the ``(name, sfr)`` pairs the widget reads."""
        if self.kind in MULTI_KINDS:
            return [(v["name"], v["sfr"]) for v in self.vars]
        if self.kind in STATIC_KINDS or not self.name:
            return []
        return [(self.name, self.sfr)]

    def validate(self):
        """Check the widget.

        Raises:
            ValueError: If the kind is unknown, the limits are inverted, the variable is missing or the props are too large.
        """
        if self.kind not in WIDGET_KINDS:
            raise ValueError(f"unknown widget kind {self.kind!r}")
        if self.kind in VALUE_KINDS and not self.name:
            raise ValueError(f"a {self.kind} widget needs a variable")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum is larger than maximum")
        if self.ramp_rate < 0:
            raise ValueError("ramp_rate must not be negative")
        if len(self.vars) > MAX_VARS:
            raise ValueError(f"at most {MAX_VARS} variables per widget")
        if len(json.dumps(self.props)) > MAX_PROPS_BYTES:
            raise ValueError("widget settings too large (picture?)")


class DashboardService:
    """Widgets, arming, ramped writes and restore."""

    def __init__(self, device: Device):
        """Create an empty dashboard in Read/write (armed).

        Args:
            device: The target connection.
        """
        self.device = device
        self.widgets: List[Widget] = []
        self.poll_s = DEFAULT_POLL_S
        self.layout = "grid"
        self.canvas: Dict[str, Any] = dict(DEFAULT_CANVAS)
        self.loggers: Dict[str, DataLogger] = {}
        self.file_path = ""            # the dashboard file opened or saved last
        self._saved_key = ""
        # checks the CSV file of a logger (the shared folders of the app); set by the app
        self.check_path: Callable[[str], str] = lambda p: p
        self.armed = True              # Read/write by default; Read only is the choice of the user
        self.originals: Dict[str, Any] = {}      # "sfr:name" -> value before the first write since arming
        self._ramps: Dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        device.on_disconnect(self._on_disconnect)

    # ------------------------------------------------------------------ layout

    def to_dict(self) -> Dict[str, Any]:
        """Return the layout (for sessions)."""
        with self._lock:
            return {"poll_s": self.poll_s, "layout": self.layout, "canvas": dict(self.canvas),
                    "widgets": [asdict(w) for w in self.widgets]}

    def status(self) -> Dict[str, Any]:
        """Return the layout, the safety state, the data loggers and the dashboard file (name, modified)."""
        data = self.to_dict()
        layout_key = json.dumps(data, sort_keys=True, default=str)
        with self._lock:
            data.update(armed=self.armed, changed=sorted(self.originals), ramping=sorted(self._ramps),
                        loggers={i: lg.status() for i, lg in self.loggers.items()},
                        file=self.file_path, file_modified=bool(self.file_path) and layout_key != self._saved_key)
        return data

    def mark_saved(self, path: str):
        """The dashboard equals the file ``path`` now (opened or saved)."""
        self.file_path = path
        self._saved_key = json.dumps(self.to_dict(), sort_keys=True, default=str)
        self._publish()

    def _publish(self):
        self.device.bus.publish("dashboard_state", self.status())

    def load(self, data: Dict[str, Any]):
        """Replace the layout.

        Args:
            data: As returned by :meth:`to_dict`.
        """
        data = data or {}
        widgets = []
        for item in data.get("widgets", [])[:MAX_WIDGETS]:
            widget = Widget.from_dict(item)
            try:
                widget.validate()
            except ValueError as e:
                logging.warning("dashboard widget %s skipped: %s", widget.id, e)
                continue
            widgets.append(widget)
        canvas = dict(DEFAULT_CANVAS, **{k: v for k, v in (data.get("canvas") or {}).items() if k in DEFAULT_CANVAS})
        with self._lock:
            self.widgets = widgets
            self.poll_s = min(MAX_POLL_S, max(MIN_POLL_S, float(data.get("poll_s", self.poll_s))))
            self.layout = data.get("layout") if data.get("layout") in LAYOUTS else "grid"
            self.canvas = {k: max(1, int(v)) for k, v in canvas.items()}
        self._drop_loggers()
        self._publish()

    def upsert(self, data: Dict[str, Any]) -> Widget:
        """Add a widget, or replace the widget with the same id.

        Args:
            data: The widget fields.

        Raises:
            ValueError: If the limits are inverted, the kind is unknown or the variable is missing.
        """
        widget = Widget.from_dict(data)
        widget.validate()
        with self._lock:
            if len(self.widgets) >= MAX_WIDGETS and all(w.id != widget.id for w in self.widgets):
                raise ValueError(f"at most {MAX_WIDGETS} widgets")
            self.widgets = [w for w in self.widgets if w.id != widget.id] + [widget]
        self._publish()
        return widget

    def remove(self, widget_id: str):
        """Remove a widget (no error if it does not exist)."""
        with self._lock:
            self.widgets = [w for w in self.widgets if w.id != widget_id]
        self._drop_loggers()
        self._publish()

    # ------------------------------------------------------------------ data loggers

    def _drop_loggers(self):
        """Stop the loggers whose widget is gone."""
        with self._lock:
            ids = {w.id for w in self.widgets}
            gone = [i for i in self.loggers if i not in ids]
            stopped = [self.loggers.pop(i) for i in gone]
        for logger in stopped:
            logger.stop()

    def logger_start(self, widget_id: str) -> Dict[str, Any]:
        """Start the data logger of a logger widget (logs every dashboard variable if it has none of its own).

        Raises:
            KeyError: If there is no such widget.
            ValueError: If it is not a logger or a setting is wrong.
            NotConnectedError: If the target is not connected.
        """
        widget = self.widget(widget_id)
        if widget.kind != "logger":
            raise ValueError("not a data logger")
        if not self.device.connected:
            raise NotConnectedError("not connected")
        if widget.vars:
            variables = [(v["name"], v["sfr"], v["label"] or v["name"]) for v in widget.vars]
        else:
            with self._lock:
                pairs = dict.fromkeys(p for w in self.widgets if w.kind != "logger" for p in w.variables())
            variables = [(name, sfr, name) for name, sfr in pairs]
        config = LoggerConfig.from_props(widget.props, variables)
        config.file = self.check_path(config.file)
        with self._lock:
            old = self.loggers.get(widget_id)
        if old and old.running:
            old.stop()
        logger = DataLogger(self.device, config, self._publish)
        with self._lock:
            self.loggers[widget_id] = logger
        logger.start()
        return logger.status()

    def logger_stop(self, widget_id: str) -> Dict[str, Any]:
        """Stop a data logger (no error if it does not run)."""
        with self._lock:
            logger = self.loggers.get(widget_id)
        if logger:
            logger.stop()
            return logger.status()
        return {"running": False}

    def logger_pause(self, widget_id: str, paused: bool) -> Dict[str, Any]:
        """Pause or resume a data logger.

        Raises:
            KeyError: If the logger does not run.
        """
        with self._lock:
            logger = self.loggers.get(widget_id)
        if not logger or not logger.running:
            raise KeyError("the logger does not run")
        logger.pause(paused)
        return logger.status()

    def widget(self, widget_id: str) -> Widget:
        """Return a widget.

        Raises:
            KeyError: If there is no widget with this id.
        """
        with self._lock:
            for w in self.widgets:
                if w.id == widget_id:
                    return w
        raise KeyError(widget_id)

    # ------------------------------------------------------------------ safety

    def arm(self):
        """Allow writes and start tracking the changed values."""
        with self._lock:
            self.armed = True
            self.originals = {}
        self._publish()

    def disarm(self):
        """Stop accepting writes; running ramps stop where they are."""
        with self._lock:
            self.armed = False
            for cancel in self._ramps.values():
                cancel.set()
        self._publish()

    def write(self, widget_id: str, value, element: Optional[int] = None) -> Dict[str, Any]:
        """Write a value through a widget, within its limits and with its ramp.

        Args:
            widget_id: The widget.
            value: The target value.
            element: Array element index for array widgets.

        Returns:
            Dict[str, Any]: ``{"name", "target", "ramp"}``.

        Raises:
            NotArmedError: If the dashboard is not armed.
            ValueError: If the value is outside the widget limits or the widget is read-only.
        """
        widget = self.widget(widget_id)
        if not self.armed:
            raise NotArmedError("the dashboard is read only: switch it to Read/write first")
        if not widget.writable or widget.kind not in VALUE_KINDS:
            raise ValueError(f"widget {widget.label or widget.name or widget.kind} is read-only")
        value = float(value)
        # value, limits and ramp rate are in the widget's units (gain and offset); the target gets the raw value
        if widget.minimum is not None and value < widget.minimum:
            raise ValueError(f"{value:g} is below the minimum {widget.minimum:g}")
        if widget.maximum is not None and value > widget.maximum:
            raise ValueError(f"{value:g} is above the maximum {widget.maximum:g}")
        gain, offset = widget.scaling()
        name = widget.name if element is None else f"{widget.name}[{int(element)}]"
        if (gain, offset) != (1.0, 0.0):
            value = (value - offset) / gain
            variable = self.device.variable(name, widget.sfr)
            if variable.is_integer() or variable.is_enum():
                value = float(round(value))             # the nearest raw value of an integer variable
        key = f"{int(widget.sfr)}:{name}"
        current = self.device.read(name, widget.sfr)
        with self._lock:
            if key not in self.originals:
                self.originals[key] = current
            previous = self._ramps.pop(key, None)
        if previous:
            previous.set()
        ramp = widget.ramp_rate > 0 and isinstance(current, (int, float)) and current != value
        if ramp:
            cancel = threading.Event()
            with self._lock:
                self._ramps[key] = cancel
            threading.Thread(target=self._ramp, args=(key, name, widget.sfr, float(current), value,
                                                      widget.ramp_rate / abs(gain), cancel), daemon=True).start()
        else:
            self.device.write(name, value, widget.sfr)
        self._publish()
        return {"name": name, "target": value, "ramp": ramp}

    def _ramp(self, key: str, name: str, sfr: bool, start: float, target: float, rate: float,
              cancel: threading.Event):
        variable = self.device.variable(name, sfr)
        integer = variable.is_integer() or variable.is_enum()
        t0 = time.monotonic()
        duration = abs(target - start) / rate
        try:
            while not cancel.is_set():
                fraction = min(1.0, (time.monotonic() - t0) / duration) if duration > 0 else 1.0
                value = start + (target - start) * fraction
                self.device.write(name, round(value) if integer else value, sfr)
                if fraction >= 1.0:
                    break
                cancel.wait(RAMP_STEP_S)
        except NotConnectedError:
            pass
        except Exception as e:  # noqa: BLE001 - report the failed ramp
            logging.exception("ramp of %s failed", name)
            self.device.bus.publish("error", {"source": "dashboard", "message": f"{name}: {e}"})
        finally:
            with self._lock:
                if self._ramps.get(key) is cancel:
                    del self._ramps[key]
            self._publish()

    def restore(self) -> List[str]:
        """Write back every value changed since arming, then disarm.

        Returns:
            List[str]: The names written back.
        """
        with self._lock:
            for cancel in self._ramps.values():
                cancel.set()
            originals = dict(self.originals)
        restored = []
        for key, value in originals.items():
            sfr, name = key.split(":", 1)
            if value is None:
                continue
            try:
                self.device.write(name, value, sfr == "1")
                restored.append(name)
            except Exception as e:  # noqa: BLE001 - restore the others
                self.device.bus.publish("error", {"source": "dashboard", "message": f"restore {name}: {e}"})
        with self._lock:
            self.originals = {}
        self._publish()
        return restored

    def _on_disconnect(self):
        with self._lock:
            for cancel in self._ramps.values():
                cancel.set()

    # ------------------------------------------------------------------ polling

    def read_once(self) -> Dict[str, Any]:
        """Read every widget variable now and publish the values."""
        with self._lock:
            targets = {pair for w in self.widgets if w.kind != "logger" for pair in w.variables()}
        values = {}
        for name, sfr in targets:
            try:
                values[f"{int(sfr)}:{name}"] = json_value(self.device.read(name, sfr))
            except NotConnectedError:
                raise
            except Exception:  # noqa: BLE001
                values[f"{int(sfr)}:{name}"] = None
        payload = {"time": time.time(), "values": values}
        if values:
            self.device.bus.publish("dashboard_values", payload)
        return payload

    def start(self):
        """Start the polling thread."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="pyx2cscope-dashboard", daemon=True)
        self._thread.start()

    def stop(self):
        """Stop the polling thread and every ramp."""
        self._stop.set()
        self.disarm()
        with self._lock:
            loggers = list(self.loggers.values())
        for logger in loggers:
            logger.stop()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self):
        while not self._stop.is_set():
            started = time.monotonic()
            if self.device.connected and self.widgets and self.device.bus.subscriber_count:
                try:
                    self.read_once()
                except NotConnectedError:
                    pass
                except Exception:  # noqa: BLE001
                    logging.exception("dashboard polling failed")
            self._stop.wait(max(0.0, self.poll_s - (time.monotonic() - started)))
