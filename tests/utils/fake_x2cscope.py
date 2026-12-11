"""In-memory stand-in for X2CScope, used by the tests of the application backend (pyx2cscope.app)."""

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from pyx2cscope.stream import StreamData

INT16_MIN, INT16_MAX = -32768, 32767
UINT8_MAX = 255
CAPTURE_SAMPLES = 100
STREAM_RATE_HZ = 1000


@dataclass
class FakeInfo:
    """Like VariableInfo."""

    name: str
    type: str = "int"
    byte_size: int = 2
    bit_size: int = 0
    bit_offset: int = 0
    address: int = 0x1000
    array_size: int = 0
    valid_values: Dict[str, int] = field(default_factory=dict)


class FakeVariable:
    """A variable stored in the fake target memory."""

    def __init__(self, target: "FakeX2CScope", info: FakeInfo, integer=True, signed=True, low=INT16_MIN,
                 high=INT16_MAX):
        """Create a variable with its value range."""
        self.target = target
        self.info = info
        self._integer = integer
        self._signed = signed
        self._range = (low, high)

    def get_value(self):
        """Fake of get_value."""
        self.target.reads += 1
        if self.target.fail_reads:
            return None
        value = self.target.memory[self.info.name]
        return list(value) if isinstance(value, list) else value

    def set_value(self, value):
        """Fake of set_value."""
        low, high = self._range
        if not low <= value <= high:
            raise ValueError(f"Value = {value}, is outside of the range {low} - {high}")
        self.target.memory[self.info.name] = value
        self.target.writes.append((self.info.name, value))

    def is_array(self):
        """Fake of is_array."""
        return bool(self.info.array_size)

    def is_integer(self):
        """Fake of is_integer."""
        return self._integer

    def is_signed(self):
        """Fake of is_signed."""
        return self._signed

    def is_enum(self):
        """Fake of is_enum."""
        return bool(self.info.valid_values)

    def get_width(self):
        """Fake of get_width."""
        return self.info.byte_size

    def _get_min_max_values(self):
        """Fake of _get_min_max_values."""
        return self._range


class FakeX2CScope:
    """Fake target: a few variables, a scope that captures a sine and an optional stream."""

    instances: List["FakeX2CScope"] = []

    def __init__(self, streaming: bool = True, **kwargs):
        """Create the fake."""
        self.kwargs = kwargs
        self.streaming = streaming
        self.connected = True
        self.reads = 0
        self.writes: List[tuple] = []
        self.fail_reads = False
        self.memory = {"speed": 100, "gain": 1.5, "flag": 0, "mode": 1, "buf": [1, 2, 3, 4],
                       "buf[0]": 1, "buf[1]": 2, "LATE": 0}
        self.scope_channels: List[str] = []
        self.trigger = None
        self.sample_time = 1
        self._capture_at: Optional[float] = None
        self._stream_started: Optional[float] = None
        self._stream_sent = 0
        self._stream_channels: List[str] = []
        self.lock = threading.Lock()
        FakeX2CScope.instances.append(self)

    # ------------------------------------------------------------------ X2CScope API

    def import_variables(self, filename):
        """Fake of import_variables."""
        self.elf = filename

    def get_device_info(self):
        """Fake of get_device_info."""
        return {"processor_id": "FAKE", "uc_width": "32-bit", "date": "Jan 12026", "time": "1200",
                "monitor_date": "Jan 12026", "monitor_time": "1200", "monitor_version": 5}

    def list_variables(self):
        """Fake of list_variables."""
        return ["speed", "gain", "flag", "mode", "buf", "buf[0]", "buf[1]"]

    def list_sfr(self):
        """Fake of list_sfr."""
        return ["LATE"]

    def get_variable(self, name, sfr=False):
        """Fake of get_variable."""
        if sfr:
            return FakeVariable(self, FakeInfo(name, "uint16", 2), signed=False, low=0, high=65535) \
                if name == "LATE" else None
        infos = {
            "speed": (FakeInfo("speed", "int16_t", 2), {}),
            "gain": (FakeInfo("gain", "float", 4), {"integer": False, "low": -1e30, "high": 1e30}),
            "flag": (FakeInfo("flag", "uint8", 1, bit_size=1, bit_offset=3), {"signed": False, "low": 0, "high": 1}),
            "mode": (FakeInfo("mode", "enum", 1, valid_values={"OFF": 0, "ON": 1, "FAULT": 2}),
                     {"signed": False, "low": 0, "high": UINT8_MAX}),
            "buf": (FakeInfo("buf", "int16_t", 8, array_size=4), {}),
            "buf[0]": (FakeInfo("buf[0]", "int16_t", 2), {}),
            "buf[1]": (FakeInfo("buf[1]", "int16_t", 2), {}),
        }
        if name not in infos:
            return None
        info, opts = infos[name]
        return FakeVariable(self, info, **opts)

    def disconnect(self):
        """Fake of disconnect."""
        self.connected = False

    def supports_streaming(self):
        """Fake of supports_streaming."""
        return self.streaming

    # scope
    def clear_all_scope_channel(self):
        """Fake of clear_all_scope_channel."""
        self.scope_channels = []

    def add_scope_channel(self, variable, trigger=False):
        """Fake of add_scope_channel."""
        self.scope_channels.append(variable.info.name)

    def set_sample_time(self, sample_time):
        """Fake of set_sample_time."""
        self.sample_time = sample_time

    def set_scope_trigger(self, config):
        """Fake of set_scope_trigger."""
        self.trigger = config

    def reset_scope_trigger(self):
        """Fake of reset_scope_trigger."""
        self.trigger = None

    def request_scope_data(self):
        """Fake of request_scope_data; like the firmware, no capture while streaming."""
        if self.is_streaming():
            raise RuntimeError("the scope is streaming: stop the stream (stop_stream()) before a capture")
        self._capture_at = time.monotonic() + 0.05

    def is_scope_data_ready(self):
        """Fake of is_scope_data_ready."""
        return self._capture_at is not None and time.monotonic() >= self._capture_at

    def get_scope_channel_data(self, valid_data=True):
        """Fake of get_scope_channel_data."""
        self._capture_at = None
        return {name: [round(1000 * math.sin(i / 10)) for i in range(CAPTURE_SAMPLES)] for name in self.scope_channels}

    # stream
    def start_stream(self, variables, stream_sample_time=1, update_frequency_hz=None, auto_stream_sample_time=True,
                     **kwargs):
        """Fake of start_stream."""
        if not self.streaming:
            raise RuntimeError("The firmware does not support scope streaming")
        self._stream_channels = [v.info.name for v in variables]
        self._capture_at = None              # the stream replaces a running capture
        self._stream_started = time.monotonic()
        self._stream_sent = 0
        self.stream_frequency = update_frequency_hz
        return self

    def get_stream_data(self):
        """Fake of get_stream_data."""
        if self._stream_started is None:
            return StreamData(update_frequency_hz=self.stream_frequency if self._stream_channels else None)
        due = int((time.monotonic() - self._stream_started) * STREAM_RATE_HZ)
        ticks = list(range(self._stream_sent, due))
        self._stream_sent = due
        data = StreamData(ticks=ticks, update_frequency_hz=self.stream_frequency)
        data.channels = {name: [float(t % 100) for t in ticks] for name in self._stream_channels}
        return data

    def stop_stream(self):
        """Fake of stop_stream."""
        self._stream_started = None

    def is_streaming(self):
        """Fake of is_streaming."""
        return self._stream_started is not None
