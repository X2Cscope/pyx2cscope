"""Triggered scope captures (the scope buffer on the target), published as topic ``scope``."""

import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from pyx2cscope.app.device import Device, NotConnectedError, json_value

MAX_SCOPE_CHANNELS = 8
POLL_S = 0.05
DEFAULT_UPDATE_FREQUENCY_HZ = 20_000.0


@dataclass
class ScopeChannelConfig:
    """One scope channel."""

    name: str
    sfr: bool = False
    gain: float = 1.0
    offset: float = 0.0
    visible: bool = True
    color: str = ""               # CSS colour of the trace; "" uses the default colour of the channel slot

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScopeChannelConfig":
        """Create a channel from a dict, ignoring unknown keys."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class TriggerSettings:
    """Trigger of a capture; ``enabled`` False gives a free-running (auto) capture."""

    enabled: bool = False
    channel: str = ""
    level: float = 0.0
    edge: str = "rising"
    delay: int = 0

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TriggerSettings":
        """Create settings from a dict, ignoring unknown keys."""
        return cls(**{k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__})


@dataclass
class ScopeConfig:
    """Channels, trigger and sample factor of the scope."""

    channels: List[ScopeChannelConfig] = field(default_factory=list)
    trigger: TriggerSettings = field(default_factory=TriggerSettings)
    sample_time: int = 1
    roll_window_s: float = 2.0        # Roll: time window shown while following
    roll_keep_s: float = 600.0        # Roll: length of the recording kept (timeline)
    auto_sample_time: bool = True     # Roll: raise the sample factor while samples are lost

    def to_dict(self) -> Dict[str, Any]:
        """Return the configuration as a dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScopeConfig":
        """Create a configuration from a dict.

        Raises:
            ValueError: If there are more than eight channels.
        """
        data = data or {}
        channels = [ScopeChannelConfig.from_dict(c) for c in data.get("channels", [])]
        if len(channels) > MAX_SCOPE_CHANNELS:
            raise ValueError(f"at most {MAX_SCOPE_CHANNELS} scope channels")
        return cls(channels=channels, trigger=TriggerSettings.from_dict(data.get("trigger")),
                   sample_time=max(1, int(data.get("sample_time", 1))),
                   roll_window_s=min(3600.0, max(1e-4, float(data.get("roll_window_s", 2.0)))),
                   roll_keep_s=min(3600.0, max(10.0, float(data.get("roll_keep_s", 600.0)))),
                   auto_sample_time=bool(data.get("auto_sample_time", True)))


class ScopeService:
    """Runs single or continuous captures in a thread."""

    def __init__(self, device: Device):
        """Create an idle scope.

        Args:
            device: The target connection.
        """
        self.device = device
        self.config = ScopeConfig()
        self.update_frequency_hz = DEFAULT_UPDATE_FREQUENCY_HZ
        self.state = "idle"           # idle, single, continuous
        self.captures = 0
        self.last: Optional[Dict[str, Any]] = None
        self._applied = self.config
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        device.on_disconnect(self._on_disconnect)

    def set_config(self, data: Dict[str, Any]) -> ScopeConfig:
        """Replace the configuration; a running capture uses it from the next capture on.

        Args:
            data: As returned by :meth:`ScopeConfig.to_dict`.
        """
        config = ScopeConfig.from_dict(data)
        with self._lock:
            self.config = config
        self._publish_state()
        return config

    def clear_capture(self):
        """Forget the last capture (a new session): the Scope view shows no old data."""
        self.last = None
        self.captures = 0
        self.device.bus.publish("scope", None)

    def status(self) -> Dict[str, Any]:
        """Return state, configuration and the number of captures."""
        return {"state": self.state, "config": self.config.to_dict(), "captures": self.captures,
                "update_frequency_hz": self.update_frequency_hz}

    def _publish_state(self):
        self.device.bus.publish("scope_state", self.status())

    def start(self, single: bool = False):
        """Start capturing.

        Args:
            single: One capture only; otherwise capture again after each one.

        Raises:
            NotConnectedError: If not connected.
            ValueError: If no channel is configured or a channel is unknown.
        """
        if not self.device.connected:
            raise NotConnectedError("not connected")
        if not self.config.channels:
            raise ValueError("add at least one scope channel")
        self.stop()
        self._configure()
        self.state = "single" if single else "continuous"
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="pyx2cscope-scope", daemon=True)
        self._thread.start()
        self._publish_state()

    def stop(self):
        """Stop capturing (the current capture is abandoned)."""
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)
        self._thread = None
        if self.state != "idle":
            self.state = "idle"
            self._publish_state()

    def _on_disconnect(self):
        self._stop.set()
        self.state = "idle"

    def _configure(self):
        from pyx2cscope.x2cscope import TriggerConfig

        config = self.config
        variables = [self.device.variable(c.name, c.sfr) for c in config.channels]
        with self.device.use() as x2cscope:
            x2cscope.clear_all_scope_channel()
            for variable in variables:
                x2cscope.add_scope_channel(variable)
            x2cscope.set_sample_time(config.sample_time)
            trigger = config.trigger
            if trigger.enabled and trigger.channel:
                source = next((v for v, c in zip(variables, config.channels) if c.name == trigger.channel), None)
                if source is None:
                    source = self.device.variable(trigger.channel)
                x2cscope.set_scope_trigger(TriggerConfig(
                    source, trigger_level=trigger.level, trigger_mode=1, trigger_delay=int(trigger.delay),
                    trigger_edge=1 if trigger.edge == "rising" else 0))
            else:
                x2cscope.reset_scope_trigger()
        self._applied = config

    def _run(self):
        try:
            with self.device.use() as x2cscope:
                x2cscope.request_scope_data()
            while not self._stop.is_set():
                with self.device.use() as x2cscope:
                    ready = x2cscope.is_scope_data_ready()
                    data = x2cscope.get_scope_channel_data() if ready else None
                if data is not None:
                    self._publish_capture(data)
                    if self.state == "single" or self._stop.is_set():
                        break
                    if self.config is not self._applied:
                        self._configure()
                    with self.device.use() as x2cscope:
                        x2cscope.request_scope_data()
                self._stop.wait(POLL_S)
        except NotConnectedError:
            pass
        except Exception as e:  # noqa: BLE001 - report and stop
            logging.exception("scope capture failed")
            self.device.bus.publish("error", {"source": "scope", "message": str(e)})
        if not self._stop.is_set():
            self.state = "idle"
            self._publish_state()

    def _publish_capture(self, data: Dict[str, List[Any]]):
        config = self._applied
        dt = config.sample_time / self.update_frequency_hz if self.update_frequency_hz else 1.0
        trigger = config.trigger
        # the trigger event is at time 0: a positive delay keeps that many samples before it (they start at
        # -delay·dt), a negative delay starts the capture |delay| samples after it (at +|delay|·dt)
        pre = int(trigger.delay) if trigger.enabled else 0
        channels = {}
        settings = {c.name: c for c in config.channels}
        for name, values in data.items():
            c = settings.get(name)
            gain, offset = (c.gain, c.offset) if c else (1.0, 0.0)
            channels[name] = json_value([v * gain + offset for v in values])
        self.captures += 1
        samples = max((len(v) for v in data.values()), default=0)
        self.last = {"time": time.time(), "dt": dt, "t0": -pre * dt, "samples": samples, "channels": channels,
                     "triggered": bool(trigger.enabled), "capture": self.captures}
        self.device.bus.publish("scope", self.last)
