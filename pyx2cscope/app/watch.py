"""Watch list: variables read periodically and published to the clients (topic ``watch``)."""

import logging
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Optional

from pyx2cscope.app.device import Device, NotConnectedError, json_value

DEFAULT_WATCH_PERIOD_S = 0.25
MIN_WATCH_PERIOD_S = 0.02
MAX_WATCH_PERIOD_S = 10.0


@dataclass
class WatchItem:
    """One row of the watch list."""

    name: str
    sfr: bool = False
    live: bool = True
    scaling: float = 1.0
    offset: float = 0.0
    unit: str = ""

    def scaled(self, raw):
        """Return ``raw * scaling + offset`` (element-wise for arrays, None stays None)."""
        if raw is None:
            return None
        if isinstance(raw, (list, tuple)):
            return [self.scaled(v) for v in raw]
        try:
            return raw * self.scaling + self.offset
        except TypeError:
            return None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WatchItem":
        """Create an item from a dict, ignoring unknown keys."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class WatchService:
    """Keeps the watch list and polls its live items in a thread."""

    def __init__(self, device: Device):
        """Create an empty watch list.

        Args:
            device: The target connection.
        """
        self.device = device
        self.items: List[WatchItem] = []
        self.period_s = DEFAULT_WATCH_PERIOD_S
        self.values: Dict[str, Any] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ list

    def to_dict(self) -> Dict[str, Any]:
        """Return the watch list and the period (for sessions and the API)."""
        with self._lock:
            return {"period_s": self.period_s, "items": [asdict(i) for i in self.items]}

    def load(self, data: Dict[str, Any]):
        """Replace the watch list.

        Args:
            data: As returned by :meth:`to_dict`.
        """
        with self._lock:
            self.items = [WatchItem.from_dict(i) for i in data.get("items", [])]
            self.values = {}          # values of the previous list (maybe another firmware) are not shown
            self.set_period(data.get("period_s", self.period_s))
        self._publish_list()

    def set_period(self, period_s: float):
        """Set the polling period, limited to 20 ms ... 10 s.

        Args:
            period_s: Seconds between two reads of the live items.
        """
        self.period_s = min(MAX_WATCH_PERIOD_S, max(MIN_WATCH_PERIOD_S, float(period_s)))
        self._wake.set()

    def add(self, item: WatchItem) -> WatchItem:
        """Add an item (an item with the same name and kind is replaced).

        Args:
            item: The new row. The variable must exist when connected.

        Raises:
            UnknownVariableError: If connected and the name is not in the ELF file.
        """
        if self.device.connected:
            self.device.variable(item.name, item.sfr)
        with self._lock:
            self.items = [i for i in self.items if (i.name, i.sfr) != (item.name, item.sfr)] + [item]
        self._publish_list()
        self._wake.set()
        return item

    def update(self, name: str, sfr: bool, changes: Dict[str, Any]) -> WatchItem:
        """Change the settings of an item.

        Args:
            name: The variable name.
            sfr: True for a peripheral register.
            changes: New values of ``live``, ``scaling``, ``offset`` or ``unit``.

        Raises:
            KeyError: If the item is not in the list.
        """
        with self._lock:
            for item in self.items:
                if (item.name, item.sfr) == (name, sfr):
                    for key in ("live", "scaling", "offset", "unit"):
                        if key in changes:
                            setattr(item, key, type(getattr(item, key))(changes[key]))
                    break
            else:
                raise KeyError(name)
        self._publish_list()
        return item

    def remove(self, name: str, sfr: bool = False):
        """Remove an item (no error if it is not in the list)."""
        with self._lock:
            self.items = [i for i in self.items if (i.name, i.sfr) != (name, sfr)]
        self._publish_list()

    def clear(self):
        """Remove every item."""
        with self._lock:
            self.items = []
        self._publish_list()

    def _publish_list(self):
        self.device.bus.publish("watch_list", self.to_dict())

    # ------------------------------------------------------------------ polling

    def refresh(self, name: str, sfr: bool = False) -> Dict[str, Any]:
        """Read and publish the items a write to ``name`` changed, also items that are not live.

        A write to an array element (``buf[1]``) also refreshes the item of the array (``buf``).

        Args:
            name: The variable written.
            sfr: True for a peripheral register.

        Returns:
            Dict[str, Any]: The published payload, see :meth:`read_once`.
        """
        names = {name}
        while name.endswith("]") and "[" in name:
            name = name[:name.rindex("[")]
            names.add(name)
        return self.read_once(only_live=False, only=lambda i: i.sfr == sfr and i.name in names)

    def read_once(self, only_live: bool = True,
                  only: Optional[Callable[[WatchItem], bool]] = None) -> Dict[str, Any]:
        """Read the items now and publish the values.

        Args:
            only_live: Read only the items marked live.
            only: Read only the items for which this returns True.

        Returns:
            Dict[str, Any]: The published payload: ``{"time": ..., "values": [{name, sfr, raw, value, error}]}``.
        """
        with self._lock:
            items = [i for i in self.items if (i.live or not only_live) and (only is None or only(i))]
        rows = []
        for item in items:
            row = {"name": item.name, "sfr": item.sfr, "raw": None, "value": None, "error": None}
            try:
                raw = self.device.read(item.name, item.sfr)
                if raw is None:
                    row["error"] = "no answer"
                row["raw"] = json_value(raw)
                row["value"] = json_value(item.scaled(raw))
            except NotConnectedError:
                raise
            except Exception as e:  # noqa: BLE001 - one bad variable must not stop the list
                row["error"] = str(e) or type(e).__name__
            rows.append(row)
            self.values[f"{int(item.sfr)}:{item.name}"] = row
        payload = {"time": time.time(), "values": rows}
        if rows:
            self.device.bus.publish("watch", payload)
        return payload

    def start(self):
        """Start the polling thread (it waits while not connected)."""
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="pyx2cscope-watch", daemon=True)
        self._thread.start()

    def stop(self):
        """Stop the polling thread."""
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self):
        while not self._stop.is_set():
            started = time.monotonic()
            if self.device.connected:
                try:
                    self.read_once()
                except NotConnectedError:
                    pass
                except Exception:  # noqa: BLE001 - keep polling
                    logging.exception("watch polling failed")
            self._wake.wait(max(0.0, self.period_s - (time.monotonic() - started)))
            self._wake.clear()
