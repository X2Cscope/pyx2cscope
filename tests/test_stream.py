"""Tests for scope streaming (X2CScope.start_stream / get_stream_data / stop_stream), without hardware.

A fake LNet produces stream frames like the firmware (doc/scope_streaming.md in the X2Cscope library).
"""

import os
import struct
import threading
import time
from dataclasses import replace

import pytest

from mchplnet.framing import lnet_checksum
from mchplnet.services.frame_stream_control import (
    FLAG_CONFIG_CHANGED,
    FLAG_HOST_LOST,
    FLAG_LOST,
    FLAG_STOPPED,
    StreamStatus,
)
from pyx2cscope import stream as stream_module
from pyx2cscope.stream import (
    STOP_REASON_CONFIG,
    STOP_REASON_HOST,
    STOP_REASON_HOST_LOST,
    TICK_WRAP,
    ScopeStream,
    StreamChannel,
    default_ring_samples,
)
from pyx2cscope.x2cscope import X2CScope
from tests import data
from tests.utils.serial_stub import fake_serial

ELF_16 = os.path.join(os.path.dirname(data.__file__), "mc_foc_sl_fip_dspic33ck_mclv48v300w.elf")
RESERVED = (0x55, 0x02)
F_UPDATE = 20_000
WAIT_S = 2.0
U16_SIZE = 2
I8_SIZE = 1
SAMPLE_SIZE = U16_SIZE + I8_SIZE
NEGATIVE_I8 = -3
THREE, FOUR, FIVE, EIGHT = 3, 4, 5, 8
KEEP_ALIVE_REQUESTS_MIN = 3


def build_stream_frame(timestamp, values, prescaler=0, lost=0, flags=0):
    """Raw stream frame with samples (uint16, int8)."""
    payload = b"".join(struct.pack("<Hb", a, b) for a, b in values)
    header = struct.pack("<BBIHHB", 0x01, flags | (FLAG_LOST if lost else 0), timestamp, prescaler, lost,
                         len(values))
    body = bytes([len(header) + len(payload), 0x01]) + header + payload
    raw = bytearray([0x02])
    for byte in body:
        raw.append(byte)
        if byte in RESERVED:
            raw.append(0x00)
    raw.append(lnet_checksum(bytes([0x02]) + body))
    return bytes(raw)


class FakeLNet:
    """The LNet methods ScopeStream uses; frames are queued by the test."""

    def __init__(self):
        """Create an idle fake."""
        self.frames = []
        self.lock = threading.Lock()
        self.calls = []
        self.status = StreamStatus(False, 0, 0, 0, SAMPLE_SIZE, 1000, 0, 0)

    def push(self, raw):
        """Device sends a stream frame."""
        with self.lock:
            self.frames.append(raw)

    def start_stream(self, channels, prescaler, ring, auto, keep_alive):
        """Start: remember the arguments."""
        self.calls.append(("start", channels, prescaler, ring, auto, keep_alive))
        self.status = replace(self.status, running=True, channel_count=len(channels), prescaler=prescaler,
                              ring_samples=ring, keep_alive=keep_alive)
        return self.status

    def stop_stream(self):
        """Stop: the device sends the final frame."""
        self.calls.append(("stop",))
        self.push(build_stream_frame(0, [], flags=FLAG_STOPPED))
        self.status = replace(self.status, running=False)
        return self.status

    def get_stream_status(self):
        """Keep-alive request."""
        self.calls.append(("status",))
        return self.status

    def set_stream_prescaler(self, prescaler):
        """Change the prescaler."""
        self.calls.append(("prescaler", prescaler))
        return self.status

    def poll_stream(self):
        """Frames are already queued."""
        return len(self.frames)

    def get_stream_frames(self):
        """Return and remove the queued frames."""
        with self.lock:
            frames, self.frames = self.frames, []
        return frames


CHANNELS = [
    StreamChannel("a", U16_SIZE, lambda b: int.from_bytes(b, "little")),
    StreamChannel("b", I8_SIZE, lambda b: int.from_bytes(b, "little", signed=True)),
]


def wait_for(condition):
    """Wait until condition() is true (reader thread)."""
    end = time.monotonic() + WAIT_S
    while not condition() and time.monotonic() < end:
        time.sleep(0.005)
    return condition()


def started(lnet, **kwargs):
    """Return a started ScopeStream on the fake LNet."""
    s = ScopeStream(lnet, CHANNELS, **kwargs)
    s.start(0, 16, True)
    return s


def test_samples_are_decoded_with_ticks():
    """Values per channel, ticks from timestamp and prescaler, SYN-like bytes survive."""
    lnet = FakeLNet()
    s = started(lnet, update_frequency_hz=F_UPDATE)
    lnet.push(build_stream_frame(0, [(0x0255, NEGATIVE_I8), (2, 0x55)], prescaler=1))
    lnet.push(build_stream_frame(4, [(3, 0)], prescaler=1))
    assert wait_for(lambda: s.total_samples == THREE)
    d = s.get_data()
    assert d.ticks == [0, 2, 4]
    assert d.channels == {"a": [0x0255, 2, 3], "b": [NEGATIVE_I8, 0x55, 0]}
    assert d.time == [0.0, 2 / F_UPDATE, 4 / F_UPDATE]
    assert len(s.get_data()) == 0
    s.stop()


def test_gaps_are_reported_at_their_position():
    """A frame with lost samples marks a gap before its first sample."""
    lnet = FakeLNet()
    s = started(lnet)
    lnet.push(build_stream_frame(0, [(1, 0), (2, 0)]))
    lnet.push(build_stream_frame(7, [(3, 0)], lost=5))
    assert wait_for(lambda: s.total_samples == THREE)
    d = s.get_data()
    assert d.gaps == [(2, FIVE)] and d.lost == FIVE and s.total_lost == FIVE
    assert d.ticks == [0, 1, 7]
    s.stop()


def test_tick_wrap():
    """The 32-bit device tick is unwrapped, also when a frame crosses the wrap."""
    lnet = FakeLNet()
    s = started(lnet)
    lnet.push(build_stream_frame(TICK_WRAP - 2, [(1, 0), (2, 0), (3, 0)]))
    lnet.push(build_stream_frame(1, [(4, 0)]))
    assert wait_for(lambda: s.total_samples == FOUR)
    assert s.get_data().ticks == [TICK_WRAP - 2, TICK_WRAP - 1, TICK_WRAP, TICK_WRAP + 1]
    s.stop()


def test_tick_wrap_between_frames():
    """A frame that ends just before the wrap, the next one starts after it."""
    lnet = FakeLNet()
    s = started(lnet)
    lnet.push(build_stream_frame(TICK_WRAP - 2, [(1, 0), (2, 0)]))
    lnet.push(build_stream_frame(0, [(3, 0)]))
    lnet.push(build_stream_frame(1, [(4, 0)]))
    assert wait_for(lambda: s.total_samples == FOUR)
    assert s.get_data().ticks == [TICK_WRAP - 2, TICK_WRAP - 1, TICK_WRAP, TICK_WRAP + 1]
    s.stop()


@pytest.mark.parametrize(("flags", "reason"), [
    (0, STOP_REASON_HOST), (FLAG_CONFIG_CHANGED, STOP_REASON_CONFIG), (FLAG_HOST_LOST, STOP_REASON_HOST_LOST),
])
def test_stop_reason(flags, reason):
    """The final frame ends the stream and gives the reason."""
    lnet = FakeLNet()
    s = started(lnet)
    lnet.push(build_stream_frame(0, [], flags=FLAG_STOPPED | flags))
    assert wait_for(lambda: not s.running)
    d = s.get_data()
    assert d.stopped and d.stop_reason == reason
    s.stop()
    assert ("stop",) not in lnet.calls  # the device already stopped


def test_stop_waits_for_final_frame():
    """stop() sends Stream Control stop and the last samples stay available."""
    lnet = FakeLNet()
    s = started(lnet)
    lnet.push(build_stream_frame(0, [(1, 0)]))
    s.stop()
    d = s.get_data()
    assert d.stopped and d.ticks == [0] and not s.running


def test_keep_alive():
    """keep_alive_s is converted to update ticks; the reader thread sends status requests."""
    lnet = FakeLNet()
    s = started(lnet, update_frequency_hz=F_UPDATE, keep_alive_s=0.03)
    assert lnet.calls[0][5] == int(0.03 * F_UPDATE)
    assert wait_for(lambda: lnet.calls.count(("status",)) >= KEEP_ALIVE_REQUESTS_MIN)
    s.stop()


def test_keep_alive_needs_frequency():
    """Without update_frequency_hz the keep-alive is off."""
    lnet = FakeLNet()
    s = started(lnet, keep_alive_s=2.0)
    assert lnet.calls[0][5] == 0
    s.stop()


def test_buffer_limit(monkeypatch):
    """Samples not collected are dropped beyond MAX_BUFFERED_SAMPLES, the newest are kept."""
    limit = 5
    monkeypatch.setattr(stream_module, "MAX_BUFFERED_SAMPLES", limit)
    lnet = FakeLNet()
    s = started(lnet)
    lnet.push(build_stream_frame(0, [(i, 0) for i in range(4)]))
    lnet.push(build_stream_frame(10, [(i, 0) for i in range(4, 8)], lost=6))
    assert wait_for(lambda: s.total_samples == EIGHT)
    d = s.get_data()
    assert d.channels["a"] == [3, 4, 5, 6, 7] and d.gaps == [(1, 6)]
    s.stop()


def test_interface_restart_ends_stream():
    """A re-opened connection ends the stream with 'connection lost' (the device stopped it)."""
    lnet = FakeLNet()
    lnet.interface_restarts = 0
    s = started(lnet)
    lnet.push(build_stream_frame(0, [(1, 0)]))
    assert wait_for(lambda: s.total_samples == 1)
    lnet.interface_restarts = 1
    assert wait_for(lambda: not s.running)
    d = s.get_data()
    assert d.stopped and d.stop_reason == STOP_REASON_HOST_LOST
    s.stop()


def test_reader_error_ends_stream():
    """A communication error in the reader thread ends the stream and is kept in .error."""
    lnet = FakeLNet()

    def broken():
        raise TimeoutError("link lost")

    lnet.poll_stream = broken
    s = started(lnet)
    assert wait_for(lambda: not s.running)
    assert isinstance(s.error, TimeoutError)
    s.stop()


def test_default_ring_samples():
    """Two full frames, at least 8 samples, at most a quarter of the scope buffer."""
    assert default_ring_samples(10, 5000) == 2 * (244 // 10)
    assert default_ring_samples(100, 1000) == 2  # noqa: PLR2004
    assert default_ring_samples(1, 100000) == 2 * 244


# ------------------------------------------------------------------ X2CScope level


@pytest.fixture
def scope(mocker):
    """X2CScope on the fake serial device, reporting scope version 3."""
    fake_serial(mocker, 16)
    x2c = X2CScope(elf_file=ELF_16, port="COM11")
    x2c.lnet.scope_data = replace(x2c.lnet.scope_data, scope_version=0x83)
    return x2c


def test_start_stream_sends_variables(scope, mocker):
    """The stream channels are the given variables (address, size), independent of the scope channels."""
    names = [n for n in scope.list_variables() if scope.get_variable(n) and "[" not in n][:3]
    variables = [scope.get_variable(n) for n in names]
    scope.add_scope_channel(variables[1])            # a scope channel the stream does not use
    save = mocker.patch.object(scope.lnet, "save_parameter")
    fake = FakeLNet()
    fake.status = replace(fake.status, sample_size=variables[0].get_width() + variables[2].get_width())
    mocker.patch.object(scope.lnet, "start_stream", side_effect=fake.start_stream)
    mocker.patch.object(scope.lnet, "stop_stream", side_effect=fake.stop_stream)
    mocker.patch.object(scope.lnet, "poll_stream", side_effect=fake.poll_stream)
    mocker.patch.object(scope.lnet, "get_stream_frames", side_effect=fake.get_stream_frames)
    stream = scope.start_stream([variables[0], variables[2]], stream_sample_time=5, ring_samples=20)
    expected = [(v.info.address, v.get_width()) for v in (variables[0], variables[2])]
    assert fake.calls[0][:4] == ("start", expected, 4, 20)
    save.assert_not_called()                          # the scope configuration is not touched
    assert list(scope.get_scope_channel_list()) == [names[1]]
    assert [c.name for c in stream.channels] == [names[0], names[2]]
    assert scope.is_streaming()
    scope.stop_stream()
    assert not scope.is_streaming()


def test_start_stream_errors(scope):
    """Unsupported firmware, no variables, too many and None are rejected."""
    variable = scope.get_variable(next(n for n in scope.list_variables() if "[" not in n))
    for bad in ([], [variable] * 9, [None]):
        with pytest.raises(ValueError):
            scope.start_stream(bad)
    scope.lnet.scope_data = replace(scope.lnet.scope_data, scope_version=0x82)
    with pytest.raises(RuntimeError, match="does not support"):
        scope.start_stream([variable])


def test_get_stream_data_without_stream(scope):
    """get_stream_data() before start_stream() returns an empty chunk."""
    assert len(scope.get_stream_data()) == 0 and not scope.is_streaming()
