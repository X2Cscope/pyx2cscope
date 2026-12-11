"""Connection to the target and serialised access to the X2CScope instance.

Every call into :class:`~pyx2cscope.x2cscope.X2CScope` goes through :meth:`Device.use`, which holds one
lock, so the watch poller, the scope poller, the stream pump, REST requests and scripts never talk to the
target at the same time (mchplnet serialises single requests, the lock keeps multi-step sequences such
as "configure the scope, then request data" together).
"""

import logging
import math
import os
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional

from pyx2cscope.app.events import EventBus
from pyx2cscope.app.search import search_names

INTERFACES = ("serial", "tcp", "can")
DEFAULT_BAUD_RATE = 115200
DEFAULT_TCP_PORT = 12666
DEFAULT_CAN_BAUD_RATE = 500_000
DEFAULT_CAN_TX_ID = 0x7F1
DEFAULT_CAN_RX_ID = 0x7F0
CAN_BUS_TYPES = ("pcan_usb", "pcan_lan", "socketcan", "vector", "kvaser")


class NotConnectedError(RuntimeError):
    """Raised when the target is needed but no connection is open."""


class UnknownVariableError(KeyError):
    """Raised when a variable name is not in the ELF file."""


@dataclass
class ConnectionParams:
    """How to reach the target and which file describes its variables."""

    elf_file: str = ""
    interface: str = "serial"
    port: str = "AUTO"
    baud_rate: int = DEFAULT_BAUD_RATE
    host: str = "192.168.0.100"
    tcp_port: int = DEFAULT_TCP_PORT
    can_bustype: str = "pcan_usb"
    can_channel: Any = 1
    can_baud_rate: int = DEFAULT_CAN_BAUD_RATE
    can_id_tx: int = DEFAULT_CAN_TX_ID
    can_id_rx: int = DEFAULT_CAN_RX_ID
    can_mode: str = "standard"

    def x2cscope_kwargs(self) -> Dict[str, Any]:
        """Return the interface keyword arguments for :class:`~pyx2cscope.x2cscope.X2CScope`.

        Raises:
            ValueError: If the interface is unknown.
        """
        if self.interface == "serial":
            port = None if self.port in ("", "AUTO") else self.port
            return {"port": port, "baud_rate": int(self.baud_rate)}
        if self.interface == "tcp":
            return {"host": self.host, "tcp_port": int(self.tcp_port)}
        if self.interface == "can":
            return {"bustype": self.can_bustype, "channel": self.can_channel, "baud_rate": int(self.can_baud_rate),
                    "id_tx": int(self.can_id_tx), "id_rx": int(self.can_id_rx), "mode": self.can_mode}
        raise ValueError(f"unknown interface {self.interface!r}, use one of {', '.join(INTERFACES)}")

    def to_dict(self) -> Dict[str, Any]:
        """Return the parameters as a dict (for sessions and the API)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ConnectionParams":
        """Create parameters from a dict, ignoring unknown keys.

        Args:
            data: The parameters, e.g. from a session file.
        """
        known = {k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__}
        return cls(**known)


@dataclass
class VariableDescription:
    """What the GUI needs to know about a variable to show and edit it."""

    name: str
    sfr: bool
    type: str
    address: int
    byte_size: int
    bit_size: int = 0
    bit_offset: int = 0
    array_size: int = 0
    signed: bool = False
    integer: bool = True
    enum: Dict[str, int] = field(default_factory=dict)
    minimum: Optional[float] = None
    maximum: Optional[float] = None

    @property
    def kind(self) -> str:
        """Widget kind: ``bool``, ``enum``, ``bits``, ``int``, ``float`` or ``array``."""
        if self.array_size:
            return "array"
        if self.enum:
            return "enum"
        if self.bit_size == 1 or self.type in ("_Bool", "bool"):
            return "bool"
        if self.bit_size:
            return "bits"
        return "int" if self.integer else "float"

    def to_dict(self) -> Dict[str, Any]:
        """Return the description as a dict, with ``kind``."""
        data = asdict(self)
        data["kind"] = self.kind
        return data


def _finite(value) -> Optional[float]:
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def describe(variable, sfr: bool = False) -> VariableDescription:
    """Return the description of a :class:`~pyx2cscope.variable.variable.Variable`.

    Args:
        variable: The variable.
        sfr: True for a peripheral register.
    """
    info = variable.info
    try:
        minimum, maximum = variable._get_min_max_values()  # noqa: SLF001 - range of the type/bitfield
    except Exception:  # noqa: BLE001 - not every type has a range
        minimum = maximum = None
    enum = dict(info.valid_values or {}) if variable.is_enum() else {}
    return VariableDescription(
        name=info.name, sfr=sfr, type=str(info.type), address=int(info.address), byte_size=int(info.byte_size),
        bit_size=int(info.bit_size or 0), bit_offset=int(info.bit_offset or 0), array_size=int(info.array_size or 0),
        signed=bool(variable.is_signed()), integer=bool(variable.is_integer()), enum=enum,
        minimum=_finite(minimum), maximum=_finite(maximum),
    )


def json_value(value):
    """Return a value the JSON encoder accepts (NaN and infinity become None, lists recursively)."""
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _default_factory(**kwargs):
    from pyx2cscope.x2cscope import X2CScope  # imported late: importing it configures logging

    return X2CScope(**kwargs)


class Device:
    """The connection to one target, shared by every service and client."""

    def __init__(self, bus: EventBus, scope_factory: Optional[Callable[..., Any]] = None):
        """Create a device that is not connected.

        Args:
            bus: Where connection changes are published (topic ``status``).
            scope_factory: Creates the X2CScope instance from the interface keyword arguments (tests use a fake).
        """
        self.bus = bus
        self._factory = scope_factory or _default_factory
        self._lock = threading.RLock()
        self._x2cscope = None
        self.params = ConnectionParams()
        self.device_info: Dict[str, Any] = {}
        self.elf_mtime: Optional[float] = None
        self._variables: List[str] = []
        self._sfrs: List[str] = []
        self._disconnect_hooks: List[Callable[[], None]] = []
        # more fields of every status (the app adds the session name), also of the published ones
        self.status_extra: Optional[Callable[[], Dict[str, Any]]] = None

    # ------------------------------------------------------------------ connection

    @property
    def connected(self) -> bool:
        """True while a connection is open."""
        return self._x2cscope is not None

    @property
    def x2cscope(self):
        """The X2CScope instance, or None. Use :meth:`use` to call it."""
        return self._x2cscope

    def on_disconnect(self, hook: Callable[[], None]):
        """Register a function called (with the device lock held) before the connection closes.

        Args:
            hook: e.g. stops the stream and the scope of a service.
        """
        self._disconnect_hooks.append(hook)

    def connect(self, params: ConnectionParams) -> Dict[str, Any]:
        """Open the connection and load the variables.

        Args:
            params: Interface settings and the ELF/YML/PKL file.

        Returns:
            Dict[str, Any]: The status, see :meth:`status`.

        Raises:
            FileNotFoundError: If the variable file does not exist.
            ValueError: If the parameters are invalid.
            Exception: Whatever X2CScope raises when the target does not answer.
        """
        if not params.elf_file or not os.path.isfile(params.elf_file):
            raise FileNotFoundError(f"variable file not found: {params.elf_file or '(none)'}")
        kwargs = params.x2cscope_kwargs()
        with self._lock:
            if self.connected:
                self.disconnect()
            x2cscope = self._factory(**kwargs)
            try:
                x2cscope.import_variables(params.elf_file)
                self.device_info = dict(x2cscope.get_device_info() or {})
            except Exception:
                try:
                    x2cscope.disconnect()
                finally:
                    raise
            self._x2cscope = x2cscope
            self.params = params
            self.elf_mtime = os.path.getmtime(params.elf_file)
            self._variables = list(x2cscope.list_variables())
            self._sfrs = list(x2cscope.list_sfr())
        logging.info("connected to %s", params.interface)
        self.bus.publish("status", self.status())
        return self.status()

    def disconnect(self):
        """Close the connection (no error if none is open)."""
        with self._lock:
            x2cscope = self._x2cscope
            if x2cscope is None:
                return
            for hook in self._disconnect_hooks:
                try:
                    hook()
                except Exception:  # noqa: BLE001 - closing must go on
                    logging.exception("disconnect hook failed")
            self._x2cscope = None
            self._variables = []
            self._sfrs = []
            self.device_info = {}
            try:
                x2cscope.disconnect()
            except Exception:  # noqa: BLE001
                logging.exception("disconnect failed")
        self.bus.publish("status", self.status())

    def reload_variables(self) -> Dict[str, Any]:
        """Load the variable file again (after a rebuild) without closing the connection.

        Returns:
            Dict[str, Any]: The status.
        """
        with self.use() as x2cscope:
            x2cscope.import_variables(self.params.elf_file)
            self.elf_mtime = os.path.getmtime(self.params.elf_file)
            self._variables = list(x2cscope.list_variables())
            self._sfrs = list(x2cscope.list_sfr())
        self.bus.publish("status", self.status())
        return self.status()

    def elf_changed(self) -> bool:
        """True if the variable file changed on disk since it was loaded."""
        path = self.params.elf_file
        if not self.connected or not path or not os.path.isfile(path) or self.elf_mtime is None:
            return False
        return os.path.getmtime(path) != self.elf_mtime

    def streaming_supported(self) -> bool:
        """True if the connected firmware supports scope streaming."""
        x2cscope = self._x2cscope
        if x2cscope is None:
            return False
        try:
            return bool(x2cscope.supports_streaming())
        except Exception:  # noqa: BLE001 - old fakes / firmware without the call
            return False

    def status(self) -> Dict[str, Any]:
        """Return the connection status for the GUI (with the fields of :attr:`status_extra`)."""
        data = {
            "connected": self.connected,
            "params": self.params.to_dict(),
            "device_info": {k: str(v) for k, v in self.device_info.items()},
            "streaming": self.streaming_supported(),
            "variables": len(self._variables),
            "sfrs": len(self._sfrs),
            "elf_changed": self.elf_changed(),
        }
        if self.status_extra:
            data.update(self.status_extra())
        return data

    @contextmanager
    def use(self) -> Iterator[Any]:
        """Hold the device lock and yield the X2CScope instance.

        Raises:
            NotConnectedError: If no connection is open.
        """
        with self._lock:
            if self._x2cscope is None:
                raise NotConnectedError("not connected")
            yield self._x2cscope

    # ------------------------------------------------------------------ variables

    def search(self, text: str, sfr: bool = False, limit: int = 1000):
        """Search variable (or SFR) names.

        Args:
            text: Part of the name, case-insensitive.
            sfr: Search the peripheral registers instead of the variables.
            limit: Maximum number of names returned.

        Returns:
            tuple: The matching names and the total number of matches.
        """
        return search_names(self._sfrs if sfr else self._variables, text, limit)

    def variable(self, name: str, sfr: bool = False):
        """Return a variable.

        Args:
            name: The name, e.g. ``motor.idq[1]`` or ``LATEbits.LATE3``.
            sfr: True for a peripheral register.

        Raises:
            NotConnectedError: If no connection is open.
            UnknownVariableError: If the name is not in the ELF file.
        """
        with self.use() as x2cscope:
            variable = x2cscope.get_variable(name, sfr=sfr) if sfr else x2cscope.get_variable(name)
        if variable is None:
            raise UnknownVariableError(name)
        return variable

    def describe(self, name: str, sfr: bool = False) -> VariableDescription:
        """Return the description of a variable.

        Args:
            name: The name.
            sfr: True for a peripheral register.
        """
        return describe(self.variable(name, sfr), sfr)

    def read(self, name: str, sfr: bool = False):
        """Read a value from the target (a list for arrays, None on a communication error).

        Args:
            name: The name.
            sfr: True for a peripheral register.
        """
        variable = self.variable(name, sfr)
        with self.use():
            return variable.get_value()

    def write(self, name: str, value, sfr: bool = False):
        """Write a value to the target.

        Args:
            name: The name (an array element for arrays, e.g. ``buf[3]``).
            value: The new value.
            sfr: True for a peripheral register.

        Raises:
            ValueError: If the value is outside the range of the variable.
        """
        variable = self.variable(name, sfr)
        if variable.is_array():
            raise ValueError(f"{name} is an array, write its elements, e.g. {name}[0]")
        value = float(value)
        if variable.is_integer() or variable.is_enum():
            if not value.is_integer():
                raise ValueError(f"{name} needs an integer value")
            value = int(value)
        with self.use():
            variable.set_value(value)
