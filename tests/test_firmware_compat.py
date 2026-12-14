"""Compatibility tests against simulated devices built from the X2Cscope library versions.

Each binary in ``X2CSCOPE_SIM_DIR`` (built by ``tests/firmware_sim/build_all.sh``) is an X2Cscope
library version linked into a simulated device that serves LNet over TCP. The binary is also the ELF
file. The tests are skipped when the variable is not set or the binaries cannot run (Linux only).
"""

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from pyx2cscope.x2cscope import TriggerConfig, X2CScope

SIM_DIR = os.environ.get("X2CSCOPE_SIM_DIR", "")
SIM_BINARIES = sorted(Path(SIM_DIR).glob("sim_*")) if SIM_DIR else []
START_TIMEOUT_S = 10.0
CAPTURE_TIMEOUT_S = 10.0
POLL_S = 0.05
STREAM_TIME_S = 1.0
SIM_UPDATE_HZ = 20_000
MIN_STREAM_SAMPLES = SIM_UPDATE_HZ // 4       # the simulator runs in real time, allow slow machines
COUNTER_MASK = 0xFFFF
STRUCT_ID = 7
STRUCT_VALUE = -1234
STRUCT_GAIN = 1.5
ARRAY_INDEX = 3
ARRAY_STEP = 100
ARRAY_SPAN = 0xFF
WRITABLE_INITIAL = 42
WRITABLE_TEST = 1234
BITFIELD_TEST = 5
TRIGGER_DELAY = 50
TRIGGER_MARGIN = 5
TRIGGER_ATTEMPTS = 8
FIRST_STREAMING_LIBRARY = (3, 3)   # X2Cscope library version with scope streaming

pytestmark = pytest.mark.skipif(
    not SIM_BINARIES or not sys.platform.startswith("linux"),
    reason="set X2CSCOPE_SIM_DIR to the simulated devices (tests/firmware_sim/build_all.sh), Linux only",
)


def _library_streams(sim_name: str) -> bool:
    """True if the library of the simulated device has scope streaming (v3.3 and later, or a branch).

    The name comes from the library ref in build_all.sh: ``sim_v3.2``, ``sim_v3.3-rc1``, ``sim_develop``.
    """
    match = re.match(r"sim_v(\d+)\.(\d+)", sim_name)
    return match is None or (int(match.group(1)), int(match.group(2))) >= FIRST_STREAMING_LIBRARY


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(params=SIM_BINARIES, ids=lambda p: p.name, scope="module")
def sim(request):
    """Start one simulated device and connect pyX2Cscope to it."""
    binary = request.param
    port = _free_port()
    proc = subprocess.Popen([str(binary), str(port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    deadline = time.time() + START_TIMEOUT_S
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            if proc.poll() is not None or time.time() > deadline:
                proc.kill()
                pytest.fail(f"{binary.name} did not start")
            time.sleep(POLL_S)
    time.sleep(POLL_S)       # the probe connection must be closed on the device side
    scope = X2CScope(elf_file=str(binary), host="127.0.0.1", tcp_port=port)
    yield binary.name, scope
    scope.disconnect()
    proc.kill()
    proc.wait()


def _var(scope, name):
    var = scope.get_variable(name)
    assert var is not None, name
    return var


def _wait_capture(scope):
    deadline = time.time() + CAPTURE_TIMEOUT_S
    while not scope.is_scope_data_ready():
        assert time.time() < deadline, "capture timed out"
        time.sleep(POLL_S)
    return scope.get_scope_channel_data()


def _consecutive(values) -> bool:
    return all((a + 1) & COUNTER_MASK == b for a, b in zip(values, values[1:]))


def test_device_info(sim):
    """The device answers with a known 32-bit processor."""
    _, scope = sim
    assert scope.get_device_info()["uc_width"] == "32-bit"


def test_read_variables(sim):
    """Scalars, struct members, array elements and float values are read correctly."""
    _, scope = sim
    first = _var(scope, "simTick").get_value()
    assert _var(scope, "simStruct.id").get_value() == STRUCT_ID
    assert _var(scope, "simStruct.value").get_value() == STRUCT_VALUE
    assert _var(scope, "simStruct.gain").get_value() == pytest.approx(STRUCT_GAIN)
    element = _var(scope, f"simArray[{ARRAY_INDEX}]").get_value()
    assert ARRAY_INDEX * ARRAY_STEP <= element <= ARRAY_INDEX * ARRAY_STEP + ARRAY_SPAN
    assert -1.0 <= _var(scope, "simSineF").get_value() <= 1.0
    assert _var(scope, "simTick").get_value() > first


def test_write_variables(sim):
    """Values and bitfields are written and the original values restored."""
    _, scope = sim
    writable = _var(scope, "simWritable")
    bits = _var(scope, "simBits.a3")
    original = writable.get_value(), bits.get_value()
    try:
        writable.set_value(WRITABLE_TEST)
        bits.set_value(BITFIELD_TEST)
        assert writable.get_value() == WRITABLE_TEST
        assert bits.get_value() == BITFIELD_TEST
        assert _var(scope, "simBits.a1").get_value() == 0
    finally:
        writable.set_value(original[0])
        bits.set_value(original[1])
    assert writable.get_value() == WRITABLE_INITIAL


def test_free_running_capture(sim):
    """A free-running capture returns consecutive samples; a second capture works as well."""
    _, scope = sim
    scope.clear_all_scope_channel()
    scope.add_scope_channel(_var(scope, "simCounter16"))
    scope.add_scope_channel(_var(scope, "simSineF"))
    scope.set_sample_time(1)
    scope.reset_scope_trigger()
    for _ in range(2):
        scope.request_scope_data()
        data = _wait_capture(scope)
        assert data["simCounter16"] and _consecutive(data["simCounter16"])
        assert len(data["simSineF"]) == len(data["simCounter16"])


def test_triggered_capture(sim):
    """A rising-edge trigger with pre-trigger samples places the event at the trigger delay."""
    _, scope = sim
    sine = _var(scope, "simSineQ15")
    scope.clear_all_scope_channel()
    scope.add_scope_channel(sine)
    scope.add_scope_channel(_var(scope, "simCounter16"))
    scope.set_sample_time(1)
    scope.set_scope_trigger(TriggerConfig(sine, trigger_level=0, trigger_mode=1,
                                          trigger_delay=TRIGGER_DELAY, trigger_edge=1))
    # If the edge comes before the pre-trigger samples are stored (within the first TRIGGER_DELAY samples
    # of a 200-sample sine period), the library does not wait: that part still holds the previous capture.
    # This happens by chance in about 1 of 4 captures; a wrong rotation would fail every attempt.
    for _ in range(TRIGGER_ATTEMPTS):
        scope.request_scope_data()
        data = _wait_capture(scope)
        if _consecutive(data["simCounter16"]):
            break
    scope.reset_scope_trigger()
    values = data["simSineQ15"]
    assert _consecutive(data["simCounter16"])
    assert values[TRIGGER_DELAY - TRIGGER_MARGIN] < 0 < values[TRIGGER_DELAY + TRIGGER_MARGIN]


def test_streaming(sim):
    """Streaming is used only with a streaming library, and then delivers every sample."""
    name, scope = sim
    assert scope.supports_streaming() == _library_streams(name)
    if not scope.supports_streaming():
        return
    scope.start_stream([_var(scope, "simCounter16")], update_frequency_hz=SIM_UPDATE_HZ)
    samples = []
    try:
        end = time.time() + STREAM_TIME_S
        while time.time() < end:
            data = scope.get_stream_data()
            assert not data.gaps and not data.stopped
            samples += data.channels["simCounter16"]
            time.sleep(POLL_S)
    finally:
        scope.stop_stream()
    assert len(samples) >= MIN_STREAM_SAMPLES
    assert _consecutive(samples)
