"""Demo target: a simulated motor drive that answers like X2CScope, for ``pyx2cscope --demo``.

The demo lets someone new try the app without hardware: ``pyx2cscope --demo`` connects every view to
:class:`DemoTarget` and opens the demo dashboard, which uses every widget type. The simulation runs in
the time of the computer:

- ``motor.enable`` starts the motor. ``motor.speedMeasured`` follows ``motor.speedReference`` (plus 500 rpm
  while ``motor.jog`` is held) with a time constant set by ``motor.kp``. ``motor.loadTorque`` drops the
  speed a little and raises the current.
- The phase currents (``motor.iabc``, ``motor.ialpha``/``motor.ibeta``) turn with the electrical angle, the
  bus voltage sags with the current and the temperature rises with the current squared.
- Too much current or temperature sets a bit in ``motor.faultFlags`` and the motor stops
  (``motor.state`` = MOTOR_FAULT); clear the bits to stop the fault.
- Bit 3 of the SFR ``LATE`` is a heartbeat LED (1 Hz running, 4 Hz in a fault), bit 5 follows ``app.userLed``.
- The scope captures from a 20 kHz control loop (triggers work) and the scope can stream (Roll mode).

Only the app uses this module (``pyx2cscope.app``); the X2CScope API it implements is the part the app and
scripts use. :func:`install_demo` copies the demo files to a folder the user can change.
"""

import logging
import math
import os
import random
import shutil
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from pyx2cscope.stream import StreamData

DEMO_DIR_NAME = "demo"
DEMO_DASHBOARD = "demo.x2cd.json"
DEMO_SCRIPT = "demo_script.py"
DEMO_VARIABLE_FILE = "simulated_motor.yml"
DEMO_PORT = "DEMO"
RESOURCES = os.path.join(os.path.dirname(__file__), "resources", DEMO_DIR_NAME)

UPDATE_FREQUENCY_HZ = 20_000.0      # call rate of the simulated X2Cscope_Update()
SCOPE_BUFFER_BYTES = 3000           # scope buffer of the simulated firmware
MAX_STREAM_RATE_HZ = 2000.0         # samples per second the simulated link streams at most
MAX_STEP_S = 0.01                   # integration step of the simulation
POLE_PAIRS = 4
RPM_TO_RAD_S = 2.0 * math.pi / 60.0
JOG_RPM = 500.0
START_TIME_S = 0.5                  # MOTOR_STARTING after enable
COAST_TAU_S = 1.5                   # speed time constant while the motor is off
SPEED_TAU_KP_S = 0.1                # speed time constant = SPEED_TAU_KP_S / kp
LOAD_DROOP_RPM = 150.0              # speed drop at load 1.0 and kp 1.0
TORQUE_CURRENT_A = 8.0              # q-current at load 1.0
MAGNETIZING_CURRENT_A = 0.5         # current of the running motor without load
ACCEL_CURRENT_A_PER_RPM_S = 0.0005  # a fast speed step needs current: too high a gain trips the overcurrent
VDC_NOMINAL_V = 24.0
VDC_DROP_V_PER_A = 0.3
VDC_NOISE_V = 0.05
CURRENT_NOISE_MA = 20.0
AMBIENT_C = 25.0
HEATING_C_PER_A2 = 0.6
THERMAL_TAU_S = 20.0
OVERCURRENT_A = 14.0
OVERTEMPERATURE_C = 85.0
STALL_S = 2.0
STALL_RPM = 50.0
STALL_MIN_REFERENCE_RPM = 200.0
COUNTER_HZ = 100.0
HEARTBEAT_BIT = 3
USER_LED_BIT = 5
HEARTBEAT_HZ = 1.0
FAULT_BLINK_HZ = 4.0
MA_PER_A = 1000.0

# motor.state
MOTOR_STATES = {"MOTOR_STOPPED": 0, "MOTOR_STARTING": 1, "MOTOR_RUNNING": 2, "MOTOR_FAULT": 3}
STOPPED, STARTING, RUNNING, FAULT = range(4)
# motor.faultFlags
FAULT_OVERCURRENT = 0x01
FAULT_OVERVOLTAGE = 0x02
FAULT_UNDERVOLTAGE = 0x04
FAULT_OVERTEMPERATURE = 0x08
FAULT_STALL = 0x10
FAULT_FLAG_BITS = 8

INT16 = (-32768, 32767)
UINT16 = (0, 65535)
FLOAT = (-3.4e38, 3.4e38)


@dataclass
class DemoInfo:
    """Like :class:`~pyx2cscope.variable.variable.VariableInfo`, plus a description."""

    name: str
    type: str
    byte_size: int
    address: int
    bit_size: int = 0
    bit_offset: int = 0
    array_size: int = 0
    valid_values: Dict[str, int] = field(default_factory=dict)
    description: str = ""


@dataclass
class _Spec:
    type: str
    byte_size: int
    low: float
    high: float
    description: str
    integer: bool = True
    signed: bool = True
    bit_size: int = 0
    array_size: int = 0
    enum: Dict[str, int] = field(default_factory=dict)


VARIABLES: Dict[str, _Spec] = {
    "motor.enable": _Spec("bool", 1, 0, 1, "1 runs the motor", signed=False),
    "motor.jog": _Spec("bool", 1, 0, 1, "1 adds 500 rpm to the speed reference (hold a button)", signed=False),
    "motor.state": _Spec("MOTOR_STATE_T", 1, 0, 255, "state machine; write MOTOR_STOPPED to stop the motor",
                         signed=False, enum=MOTOR_STATES),
    "motor.speedReference": _Spec("int16_t", 2, *INT16, "speed reference in rpm"),
    "motor.speedMeasured": _Spec("int16_t", 2, *INT16, "measured speed in rpm"),
    "motor.kp": _Spec("float", 4, *FLOAT, "speed loop gain: higher is faster", integer=False),
    "motor.loadTorque": _Spec("float", 4, *FLOAT, "load torque, 0 to 1.5 (per unit)", integer=False),
    "motor.id": _Spec("float", 4, *FLOAT, "d-axis current in A", integer=False),
    "motor.iq": _Spec("float", 4, *FLOAT, "q-axis (torque) current in A", integer=False),
    "motor.ialpha": _Spec("float", 4, *FLOAT, "alpha current in A (stator frame)", integer=False),
    "motor.ibeta": _Spec("float", 4, *FLOAT, "beta current in A (stator frame)", integer=False),
    "motor.iabc": _Spec("int16_t", 6, *INT16, "phase currents in mA", array_size=3),
    "motor.vdc": _Spec("float", 4, *FLOAT, "DC bus voltage in V", integer=False),
    "motor.temperature": _Spec("float", 4, *FLOAT, "power stage temperature in degrees C", integer=False),
    "motor.faultFlags": _Spec("uint16_t", 2, 0, (1 << FAULT_FLAG_BITS) - 1,
                              "bit 0 overcurrent, 1 overvoltage, 2 undervoltage, 3 overtemperature, 4 stall; "
                              "write 0 to clear", signed=False, bit_size=FAULT_FLAG_BITS),
    "app.counter": _Spec("uint16_t", 2, *UINT16, "counts at 100 Hz", signed=False),
    "app.userLed": _Spec("bool", 1, 0, 1, "drives bit 5 of LATE", signed=False),
}
ELEMENTS = {f"motor.iabc[{i}]": ("motor.iabc", i) for i in range(3)}
SFRS: Dict[str, _Spec] = {
    "LATE": _Spec("uint16_t", 2, *UINT16, "port E latch: bit 3 heartbeat LED, bit 5 user LED", signed=False),
}
FIRST_ADDRESS = 0x1000
SFR_ADDRESS = 0x0E20


class DemoVariable:
    """A variable of the simulated target, with the methods of :class:`~pyx2cscope.variable.variable.Variable`."""

    def __init__(self, target: "DemoTarget", info: DemoInfo, spec: _Spec):
        """Create the variable.

        Args:
            target: The simulated target that holds the value.
            info: Name, type, size and address.
            spec: Value range and number format.
        """
        self.target = target
        self.info = info
        self._spec = spec

    def get_value(self):
        """Return the current value (a list for arrays)."""
        return self.target.read(self.info.name)

    def set_value(self, value):
        """Write a value.

        Raises:
            ValueError: If the value is outside the range of the type.
        """
        low, high = self._get_min_max_values()
        if not low <= value <= high:
            raise ValueError(f"Value = {value}, is outside of the range {low} - {high}")
        self.target.write(self.info.name, int(value) if self._spec.integer else float(value))

    def __setitem__(self, index: int, value):
        """Write an array element, like ``var[1] = 5``."""
        element = self.target.get_variable(f"{self.info.name}[{index}]")
        if element is None:
            raise IndexError(index)
        element.set_value(value)

    def is_array(self) -> bool:
        """True for an array."""
        return bool(self.info.array_size)

    def is_integer(self) -> bool:
        """True for an integer type."""
        return self._spec.integer

    def is_signed(self) -> bool:
        """True for a signed type."""
        return self._spec.signed

    def is_enum(self) -> bool:
        """True for an enum."""
        return bool(self.info.valid_values)

    def get_width(self) -> int:
        """Size in bytes."""
        return self.info.byte_size

    def _get_min_max_values(self) -> Tuple[float, float]:
        return self._spec.low, self._spec.high


class DemoTarget:
    """A simulated motor drive with the part of the X2CScope API that the app and scripts use.

    Use it as ``AppCore(scope_factory=DemoTarget)``: it takes the interface keyword arguments and ignores them.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic, seed: Optional[int] = None, **kwargs):
        """Create the target with the motor stopped.

        Args:
            clock: Time in seconds (tests pass their own).
            seed: Seed of the measurement noise.
            **kwargs: Interface arguments of X2CScope (port, host, ...); not used.
        """
        self.kwargs = kwargs
        self._clock = clock
        self._random = random.Random(seed)
        self._lock = threading.RLock()
        self._start = clock()
        self._last = 0.0               # simulated time in s since the start
        self.memory: Dict[str, object] = {
            "motor.enable": 0, "motor.jog": 0, "motor.state": STOPPED, "motor.speedReference": 1000,
            "motor.speedMeasured": 0, "motor.kp": 0.5, "motor.loadTorque": 0.2, "motor.id": 0.0, "motor.iq": 0.0,
            "motor.ialpha": 0.0, "motor.ibeta": 0.0, "motor.iabc": [0, 0, 0], "motor.vdc": VDC_NOMINAL_V,
            "motor.temperature": AMBIENT_C, "motor.faultFlags": 0, "app.counter": 0, "app.userLed": 0, "LATE": 0,
        }
        self._speed = 0.0              # rpm, not rounded
        self._theta = 0.0              # electrical angle in rad
        self._current = 0.0            # current amplitude in A
        self._enabled_at: Optional[float] = None
        self._stalled_s = 0.0
        self._late_base = 0
        # scope
        self.scope_channels: List[str] = []
        self.sample_time = 1
        self.trigger = None
        self._capture: Optional[Dict[str, List]] = None
        self._capture_ready_at: Optional[float] = None
        # stream
        self._stream_channels: List[str] = []
        self._stream_factor = 1
        self._stream_frequency: Optional[float] = None
        self._stream_tick: Optional[int] = None
        self._stream_last = 0.0

    # ------------------------------------------------------------------ simulation

    def _now(self) -> float:
        return self._clock() - self._start

    def _advance(self):
        """Run the simulation up to now."""
        now = self._now()
        while self._last < now:
            dt = min(MAX_STEP_S, now - self._last)
            self._last += dt
            self._step(dt, self._last)
        self._update_outputs(now)

    def _target_speed(self) -> float:
        m = self.memory
        reference = float(m["motor.speedReference"]) + (JOG_RPM if m["motor.jog"] else 0.0)
        kp = max(float(m["motor.kp"]), 0.05)
        droop = LOAD_DROOP_RPM * float(m["motor.loadTorque"]) / kp
        return reference - math.copysign(min(droop, abs(reference)), reference)

    def _step(self, dt: float, t: float):
        m = self.memory
        if m["motor.faultFlags"]:
            m["motor.state"] = FAULT
            m["motor.enable"] = 0
            self._enabled_at = None
        elif m["motor.state"] == FAULT:
            m["motor.state"] = STOPPED
        if m["motor.enable"] and self._enabled_at is None:
            self._enabled_at = t
        elif not m["motor.enable"]:
            self._enabled_at = None
        running = self._enabled_at is not None
        if m["motor.state"] != FAULT:
            m["motor.state"] = (STARTING if t - self._enabled_at < START_TIME_S else RUNNING) if running else STOPPED
        target = self._target_speed() if running else 0.0
        tau = SPEED_TAU_KP_S / max(float(m["motor.kp"]), 0.05) if running else COAST_TAU_S
        delta = (target - self._speed) * min(dt / tau, 1.0)
        accel = delta / dt
        self._speed += delta
        load = max(0.0, float(m["motor.loadTorque"]))
        if running:
            iq = math.copysign(TORQUE_CURRENT_A * load, self._speed or 1.0) + ACCEL_CURRENT_A_PER_RPM_S * accel
            self._current = math.hypot(MAGNETIZING_CURRENT_A, iq)
            m["motor.iq"], m["motor.id"] = iq, -MAGNETIZING_CURRENT_A
        else:
            self._current = 0.0
            m["motor.iq"] = m["motor.id"] = 0.0
        self._theta = (self._theta + self._speed * RPM_TO_RAD_S * POLE_PAIRS * dt) % (2 * math.pi)
        temperature = float(m["motor.temperature"])
        heat = AMBIENT_C + HEATING_C_PER_A2 * self._current ** 2
        m["motor.temperature"] = temperature + (heat - temperature) * dt / THERMAL_TAU_S
        flags = int(m["motor.faultFlags"])
        if self._current > OVERCURRENT_A:
            flags |= FAULT_OVERCURRENT
        if m["motor.temperature"] > OVERTEMPERATURE_C:
            flags |= FAULT_OVERTEMPERATURE
        stalled = running and abs(target) > STALL_MIN_REFERENCE_RPM and abs(self._speed) < STALL_RPM
        self._stalled_s = self._stalled_s + dt if stalled else 0.0
        if self._stalled_s > STALL_S:
            flags |= FAULT_STALL
        m["motor.faultFlags"] = flags

    def _update_outputs(self, now: float):
        m = self.memory
        m["motor.speedMeasured"] = int(round(max(INT16[0], min(INT16[1], self._speed))))
        current = self._current
        m["motor.ialpha"] = current * math.cos(self._theta)
        m["motor.ibeta"] = current * math.sin(self._theta)
        m["motor.iabc"] = self._phase_currents(self._theta, current)
        m["motor.vdc"] = VDC_NOMINAL_V - VDC_DROP_V_PER_A * current + self._random.gauss(0.0, VDC_NOISE_V)
        m["app.counter"] = int(now * COUNTER_HZ) & UINT16[1]
        blink = FAULT_BLINK_HZ if m["motor.state"] == FAULT else HEARTBEAT_HZ if self._enabled_at is not None else 0
        late = self._late_base & ~((1 << HEARTBEAT_BIT) | (1 << USER_LED_BIT))
        if blink and int(now * blink * 2) % 2:
            late |= 1 << HEARTBEAT_BIT
        if m["app.userLed"]:
            late |= 1 << USER_LED_BIT
        m["LATE"] = late

    def _phase_currents(self, theta: float, current: float) -> List[int]:
        if not current:
            return [0, 0, 0]
        values = []
        for shift in (0.0, -2 * math.pi / 3, 2 * math.pi / 3):
            value = current * MA_PER_A * math.cos(theta + shift) + self._random.gauss(0.0, CURRENT_NOISE_MA)
            values.append(int(round(max(INT16[0], min(INT16[1], value)))))
        return values

    def _signal(self, name: str, dt_s: float) -> float:
        """Value of a variable ``dt_s`` seconds from now, at the current speed (for scope and stream)."""
        theta = self._theta + self._speed * RPM_TO_RAD_S * POLE_PAIRS * dt_s
        if name in ELEMENTS:
            return self._phase_currents(theta, self._current)[ELEMENTS[name][1]]
        if name == "motor.ialpha":
            return self._current * math.cos(theta)
        if name == "motor.ibeta":
            return self._current * math.sin(theta)
        value = self.memory.get(name, 0)
        return float(value[0]) if isinstance(value, list) else float(value)

    # ------------------------------------------------------------------ memory

    def read(self, name: str):
        """Return the value of a variable or SFR (a list for arrays)."""
        with self._lock:
            self._advance()
            if name in ELEMENTS:
                array, index = ELEMENTS[name]
                return self.memory[array][index]
            value = self.memory[name]
            return list(value) if isinstance(value, list) else value

    def write(self, name: str, value):
        """Write a variable or SFR; values the simulation computes are overwritten again at the next step."""
        with self._lock:
            self._advance()
            if name in ELEMENTS:
                array, index = ELEMENTS[name]
                self.memory[array][index] = value
                return
            if name == "LATE":
                self._late_base = int(value)
            elif name == "motor.state":
                if value == STOPPED:
                    self.memory["motor.enable"] = 0
                elif value in (STARTING, RUNNING):
                    self.memory["motor.enable"] = 1
                elif value == FAULT:
                    self.memory["motor.faultFlags"] = int(self.memory["motor.faultFlags"]) | FAULT_OVERCURRENT
            self.memory[name] = value
            self._update_outputs(self._now())

    # ------------------------------------------------------------------ X2CScope API: connection and variables

    def import_variables(self, filename: str):
        """The variables are built in; the file is only shown in the app."""
        logging.info("demo target: variables are simulated, %s is not read", filename)

    def get_device_info(self) -> Dict[str, object]:
        """Return the device information of the simulated firmware."""
        return {"processor_id": "Simulated motor (demo)", "uc_width": "32-bit", "date": "Dec 2026", "time": "1200",
                "appVer": 1, "monitor_date": "Dec 2026", "monitor_time": "1200", "monitor_version": 5}

    def list_variables(self) -> List[str]:
        """Return the variable names (arrays and their elements)."""
        return sorted([*VARIABLES, *ELEMENTS])

    def list_sfr(self) -> List[str]:
        """Return the SFR names."""
        return list(SFRS)

    def get_variable(self, name: str, sfr: bool = False) -> Optional[DemoVariable]:
        """Return a variable, or None if the name is unknown."""
        specs = SFRS if sfr else VARIABLES
        names = list(specs)
        if not sfr and name in ELEMENTS:
            array, index = ELEMENTS[name]
            spec = VARIABLES[array]
            element = _Spec(spec.type, spec.byte_size // spec.array_size, spec.low, spec.high,
                            f"{spec.description}, element {index}", spec.integer, spec.signed)
            address = FIRST_ADDRESS + 8 * names.index(array) + index * element.byte_size
            return DemoVariable(self, DemoInfo(name, spec.type, element.byte_size, address,
                                               description=element.description), element)
        if name not in specs:
            return None
        spec = specs[name]
        address = (SFR_ADDRESS if sfr else FIRST_ADDRESS) + 8 * names.index(name)
        info = DemoInfo(name, spec.type, spec.byte_size, address, bit_size=spec.bit_size, array_size=spec.array_size,
                        valid_values=dict(spec.enum), description=spec.description)
        return DemoVariable(self, info, spec)

    def disconnect(self):
        """Close the simulated connection (stops a stream)."""
        self.stop_stream()

    # ------------------------------------------------------------------ X2CScope API: scope

    def clear_all_scope_channel(self):
        """Remove every scope channel."""
        self.scope_channels = []

    def add_scope_channel(self, variable: DemoVariable, trigger: bool = False):
        """Add a scope channel (at most 8)."""
        if len(self.scope_channels) >= 8:  # noqa: PLR2004 - the scope has 8 channels
            raise ValueError("the scope has at most 8 channels")
        self.scope_channels.append(variable.info.name)

    def remove_scope_channel(self, variable: DemoVariable):
        """Remove a scope channel."""
        self.scope_channels = [c for c in self.scope_channels if c != variable.info.name]

    def set_sample_time(self, sample_time: int):
        """Store every n-th sample of the 20 kHz loop."""
        self.sample_time = max(1, int(sample_time))

    def set_scope_trigger(self, config):
        """Set a trigger (:class:`~pyx2cscope.x2cscope.TriggerConfig`)."""
        self.trigger = config

    def reset_scope_trigger(self):
        """Free-running capture."""
        self.trigger = None

    def _buffer_samples(self) -> int:
        size = sum(self.get_variable(c).info.byte_size for c in self.scope_channels) or 1
        return SCOPE_BUFFER_BYTES // size

    def get_scope_sample_time(self, real_sample_time: float) -> float:
        """Return the length of a capture in ms for a scope call period of ``real_sample_time`` µs."""
        return self._buffer_samples() * self.sample_time * real_sample_time / MA_PER_A

    def request_scope_data(self):
        """Start a capture; it is ready when the simulated buffer is full (and the trigger fired)."""
        if self.is_streaming():
            raise RuntimeError("the scope is streaming: stop the stream (stop_stream()) before a capture")
        with self._lock:
            self._advance()
            samples = self._buffer_samples()
            dt = self.sample_time / UPDATE_FREQUENCY_HZ
            found = self._trigger_start(samples, dt)
            if found is None:
                self._capture, self._capture_ready_at = None, None      # waits for a trigger that never fires
                return
            start, trigger_name, trigger_series = found
            self._capture = {}
            for c in self.scope_channels:
                if c == trigger_name and len(trigger_series) >= start + samples:
                    # the samples the trigger looked at (with their noise), so the edge is where it fired
                    self._capture[c] = trigger_series[start:start + samples]
                else:
                    self._capture[c] = [self._scope_value(c, (start + i) * dt) for i in range(samples)]
            self._capture_ready_at = self._clock() + (start + samples) * dt

    def _scope_value(self, name: str, dt_s: float):
        return self._stored(name, self._signal(name, dt_s))

    @staticmethod
    def _stored(name: str, value: float):
        """The value as the target stores it (integers for integer variables)."""
        spec = VARIABLES.get(name) or VARIABLES.get(ELEMENTS.get(name, ("",))[0])
        return int(round(value)) if spec is None or spec.integer else value

    def _trigger_start(self, samples: int, dt: float) -> Optional[Tuple[int, str, List[float]]]:
        """Return the index of the first stored sample, the trigger variable and its samples from now.

        Returns None if the trigger does not fire within a few buffers (the capture then never gets ready).
        """
        trigger = self.trigger
        if trigger is None or not getattr(trigger, "trigger_mode", 1):
            return 0, "", []
        name = trigger.variable.info.name
        delay = int(trigger.trigger_delay)
        pre = max(delay, 0)
        level = float(trigger.trigger_level)
        rising = bool(trigger.trigger_edge)
        series = [self._scope_value(name, 0.0)]
        for i in range(1, 4 * samples + pre):
            series.append(self._scope_value(name, i * dt))
            previous, value = series[-2], series[-1]
            if i >= pre and ((previous < level <= value) if rising else (previous > level >= value)):
                start = i - pre if delay >= 0 else i - delay
                series += [self._scope_value(name, k * dt) for k in range(len(series), start + samples)]
                return start, name, series
        return None

    def is_scope_data_ready(self) -> bool:
        """True when the capture is complete."""
        return self._capture_ready_at is not None and self._clock() >= self._capture_ready_at

    def get_scope_channel_data(self, valid_data: bool = False) -> Dict[str, List]:
        """Return the captured samples per channel (the trigger rotation is already done)."""
        data = self._capture or {c: [] for c in self.scope_channels}
        self._capture, self._capture_ready_at = None, None
        return data

    # ------------------------------------------------------------------ X2CScope API: streaming

    def supports_streaming(self) -> bool:
        """The simulated firmware streams."""
        return True

    def is_streaming(self) -> bool:
        """True while a stream runs."""
        return self._stream_tick is not None

    def start_stream(self, variables, stream_sample_time: int = 1, update_frequency_hz: Optional[float] = None,
                     auto_stream_sample_time: bool = True, **kwargs):
        """Stream 1 to 8 variables; the simulated link streams at most 2000 samples per second."""
        if not 1 <= len(variables) <= 8:  # noqa: PLR2004 - the scope has 8 channels
            raise ValueError("stream 1 to 8 variables")
        with self._lock:
            self._advance()
            self._stream_channels = [v.info.name for v in variables]
            factor = max(1, int(stream_sample_time))
            if auto_stream_sample_time:
                factor = max(factor, math.ceil(UPDATE_FREQUENCY_HZ / MAX_STREAM_RATE_HZ))
            self._stream_factor = factor
            self._stream_frequency = update_frequency_hz
            self._stream_tick = 0
            self._stream_last = self._now()
            self._capture, self._capture_ready_at = None, None
        return self

    def get_stream_data(self) -> StreamData:
        """Return the samples streamed since the last call."""
        with self._lock:
            if self._stream_tick is None:
                return StreamData(update_frequency_hz=self._stream_frequency)
            self._advance()
            now = self._now()
            step = self._stream_factor
            due = int((now - self._stream_last) * UPDATE_FREQUENCY_HZ) // step
            ticks = [self._stream_tick + (i + 1) * step for i in range(due)]
            back = [(due - 1 - i) * step / UPDATE_FREQUENCY_HZ for i in range(due)]
            data = StreamData(ticks=ticks, update_frequency_hz=self._stream_frequency)
            data.channels = {c: [self._scope_value(c, -b) for b in back] for c in self._stream_channels}
            if due:
                self._stream_tick = ticks[-1]
                self._stream_last += due * step / UPDATE_FREQUENCY_HZ
            return data

    def stop_stream(self):
        """Stop the stream."""
        self._stream_tick = None


def variable_file_text() -> str:
    """Return the text of the demo's variable file: a list of the simulated variables (YAML)."""
    lines = ["# Variables of the simulated motor of pyx2cscope --demo.",
             "# The demo target does not read this file: the app shows it as the variable file of the connection.",
             "variables:"]
    for name, spec in VARIABLES.items():
        lines.append(f"  {name}: {{type: {spec.type}, description: \"{spec.description}\"}}")
    lines.append("sfrs:")
    for name, spec in SFRS.items():
        lines.append(f"  {name}: {{type: {spec.type}, description: \"{spec.description}\"}}")
    return "\n".join(lines) + "\n"


def install_demo(folder: str) -> str:
    """Copy the demo files to ``folder/demo`` (files that are there already are kept) and return the dashboard.

    Delete the folder to get the original files back.

    Args:
        folder: A folder the user can write, e.g. the user configuration folder.

    Returns:
        str: The path of the demo dashboard.
    """
    target = os.path.join(folder, DEMO_DIR_NAME)
    os.makedirs(target, exist_ok=True)
    for name in (DEMO_DASHBOARD, DEMO_SCRIPT):
        path = os.path.join(target, name)
        if not os.path.isfile(path):
            shutil.copyfile(os.path.join(RESOURCES, name), path)
    variable_file = os.path.join(target, DEMO_VARIABLE_FILE)
    if not os.path.isfile(variable_file):
        with open(variable_file, "w", encoding="utf-8") as f:
            f.write(variable_file_text())
    return os.path.join(target, DEMO_DASHBOARD)


def demo_connection(demo_dashboard: str) -> Dict[str, object]:
    """Return the connection parameters of the demo.

    Args:
        demo_dashboard: The dashboard returned by :func:`install_demo`; the variable file is next to it.
    """
    return {"elf_file": os.path.join(os.path.dirname(demo_dashboard), DEMO_VARIABLE_FILE), "interface": "serial",
            "port": DEMO_PORT}
