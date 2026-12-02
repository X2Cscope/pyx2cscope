"""Dashboard: widgets on target variables, with the write safety in the backend.

- Writes are only accepted while the dashboard is **armed**.
- Every widget can have limits (min/max); values outside are rejected, not clamped.
- Writes can be **ramped**: the value moves to the target at ``ramp_rate`` units per second.
- **Restore** writes back every value changed since arming and disarms.

The widget values are polled in their own thread (topic ``dashboard_values``), independent of the watch list.
"""

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from pyx2cscope.app.device import Device, NotConnectedError, json_value

RAMP_STEP_S = 0.05
DEFAULT_POLL_S = 0.1
MIN_POLL_S = 0.02
WIDGET_KINDS = ("auto", "bool", "enum", "bits", "int", "float", "array", "gauge", "trend", "label")


class NotArmedError(RuntimeError):
    """Raised when a dashboard write is attempted while disarmed."""


@dataclass
class Widget:
    """One dashboard tile."""

    name: str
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

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Widget":
        """Create a widget from a dict, ignoring unknown keys."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class DashboardService:
    """Widgets, arming, ramped writes and restore."""

    def __init__(self, device: Device):
        """Create an empty, disarmed dashboard.

        Args:
            device: The target connection.
        """
        self.device = device
        self.widgets: List[Widget] = []
        self.poll_s = DEFAULT_POLL_S
        self.armed = False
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
            return {"poll_s": self.poll_s, "widgets": [asdict(w) for w in self.widgets]}

    def status(self) -> Dict[str, Any]:
        """Return the layout and the safety state."""
        data = self.to_dict()
        with self._lock:
            data.update(armed=self.armed, changed=sorted(self.originals), ramping=sorted(self._ramps))
        return data

    def _publish(self):
        self.device.bus.publish("dashboard_state", self.status())

    def load(self, data: Dict[str, Any]):
        """Replace the layout.

        Args:
            data: As returned by :meth:`to_dict`.
        """
        with self._lock:
            self.widgets = [Widget.from_dict(w) for w in (data or {}).get("widgets", [])]
            self.poll_s = max(MIN_POLL_S, float((data or {}).get("poll_s", self.poll_s)))
        self._publish()

    def upsert(self, data: Dict[str, Any]) -> Widget:
        """Add a widget, or replace the widget with the same id.

        Args:
            data: The widget fields.

        Raises:
            ValueError: If the limits are inverted or the kind is unknown.
        """
        widget = Widget.from_dict(data)
        if widget.kind not in WIDGET_KINDS:
            raise ValueError(f"unknown widget kind {widget.kind!r}")
        if widget.minimum is not None and widget.maximum is not None and widget.minimum > widget.maximum:
            raise ValueError("minimum is larger than maximum")
        if widget.ramp_rate < 0:
            raise ValueError("ramp_rate must not be negative")
        with self._lock:
            self.widgets = [w for w in self.widgets if w.id != widget.id] + [widget]
        self._publish()
        return widget

    def remove(self, widget_id: str):
        """Remove a widget (no error if it does not exist)."""
        with self._lock:
            self.widgets = [w for w in self.widgets if w.id != widget_id]
        self._publish()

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
            raise NotArmedError("arm the dashboard before writing")
        if not widget.writable:
            raise ValueError(f"widget {widget.label or widget.name} is read-only")
        value = float(value)
        if widget.minimum is not None and value < widget.minimum:
            raise ValueError(f"{value:g} is below the minimum {widget.minimum:g}")
        if widget.maximum is not None and value > widget.maximum:
            raise ValueError(f"{value:g} is above the maximum {widget.maximum:g}")
        name = widget.name if element is None else f"{widget.name}[{int(element)}]"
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
                                                      widget.ramp_rate, cancel), daemon=True).start()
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
            self.armed = False
        self._publish()
        return restored

    def _on_disconnect(self):
        with self._lock:
            for cancel in self._ramps.values():
                cancel.set()
            self.armed = False

    # ------------------------------------------------------------------ polling

    def read_once(self) -> Dict[str, Any]:
        """Read every widget variable now and publish the values."""
        with self._lock:
            targets = {(w.name, w.sfr) for w in self.widgets if w.kind != "label"}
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
