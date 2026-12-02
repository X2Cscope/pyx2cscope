"""Scope streaming: continuous sampling of scope channels (firmware with X2Cscope_EnableStreaming()).

The firmware samples the scope channels in X2Cscope_Update() and pushes them as stream frames. A
reader thread drains the link, decodes the samples and keeps the device's keep-alive running; the
caller collects the samples with :meth:`ScopeStream.get_data`.

Use it through :class:`pyx2cscope.x2cscope.X2CScope`: ``start_stream()``, ``get_stream_data()``,
``stop_stream()``. Protocol: doc/scope_streaming.md in the X2Cscope firmware library.
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from numbers import Number
from typing import Callable, Dict, List, Optional, Tuple

from mchplnet.errors import LNetError
from mchplnet.lnet import LNet
from mchplnet.services.frame_stream_control import (
    FLAG_CONFIG_CHANGED,
    FLAG_HOST_LOST,
    STREAM_HEADER_SIZE,
    StreamFrame,
    StreamStatus,
    parse_stream_frame,
)

TICK_WRAP = 1 << 32
LNET_MAX_DATA = 255                 # SIZE is one byte
STREAM_MAX_DATA = LNET_MAX_DATA - STREAM_HEADER_SIZE
RING_FRAMES = 2                     # default ring: two full stream frames
RING_MIN_SAMPLES = 8
RING_MAX_ARRAY_FRACTION = 4         # the ring takes at most a quarter of the scope buffer
POLL_IDLE_S = 0.002                 # reader thread pause when nothing is buffered
KEEP_ALIVE_REQUESTS = 3             # keep-alive requests per keep-alive period
MAX_BUFFERED_SAMPLES = 2_000_000    # samples kept until get_data() is called; older ones are dropped

STOP_REASON_HOST = "stopped by the host"
STOP_REASON_CONFIG = "scope channels changed"
STOP_REASON_HOST_LOST = "keep-alive timeout or connection lost"


@dataclass
class StreamData:
    """Samples received since the last :meth:`ScopeStream.get_data` call.

    Attributes:
        ticks: X2Cscope_Update() tick of every sample since the start (tick / update_frequency_hz = s).
        channels: Values per channel name, one per tick.
        gaps: ``(index, lost)``: ``lost`` samples are missing before ``ticks[index]``.
        lost: Total number of samples lost in this chunk.
        stopped: True if the stream ended (the final frame was received).
        stop_reason: Why it ended (``STOP_REASON_*``), or None.
        update_frequency_hz: The frequency given to start_stream(), or None.
    """

    ticks: List[int] = field(default_factory=list)
    channels: Dict[str, List[Number]] = field(default_factory=dict)
    gaps: List[Tuple[int, int]] = field(default_factory=list)
    lost: int = 0
    stopped: bool = False
    stop_reason: Optional[str] = None
    update_frequency_hz: Optional[float] = None

    def __len__(self) -> int:
        """Number of samples."""
        return len(self.ticks)

    @property
    def time(self) -> List[float]:
        """Time of every sample in seconds since the start of the stream.

        Raises:
            ValueError: If start_stream() was called without update_frequency_hz.
        """
        if not self.update_frequency_hz:
            raise ValueError("time needs update_frequency_hz in start_stream(); use ticks instead")
        return [tick / self.update_frequency_hz for tick in self.ticks]


@dataclass
class StreamChannel:
    """One streamed channel: name, address, size in bytes and the conversion from bytes to a value."""

    name: str
    size: int
    convert: Callable[[bytes], Number]
    address: int = 0


def default_ring_samples(sample_size: int, array_size: int) -> int:
    """Return the default stream ring size in samples.

    Two full stream frames, so one frame can be sent while the next one fills; at least
    RING_MIN_SAMPLES and at most a quarter of the scope buffer.
    """
    per_frame = max(1, STREAM_MAX_DATA // sample_size)
    ring = max(RING_MIN_SAMPLES, RING_FRAMES * per_frame)
    limit = max(1, array_size // (RING_MAX_ARRAY_FRACTION * sample_size))
    return max(1, min(ring, limit))


class ScopeStream:
    """A running scope stream: reader thread, decoding and the collected samples."""

    def __init__(self, lnet: LNet, channels: List[StreamChannel], update_frequency_hz: Optional[float] = None,
                 keep_alive_s: Optional[float] = None):
        """Create the stream; nothing is sent until :meth:`start`.

        Args:
            lnet: The LNet connection.
            channels: The streamed channels, in scope channel order.
            update_frequency_hz: Call rate of X2Cscope_Update(); enables the time axis and keep-alive.
            keep_alive_s: Device stops if the host is silent this long; the reader thread keeps it alive.
        """
        self.lnet = lnet
        self.channels = channels
        self.sample_size = sum(c.size for c in channels)
        self.update_frequency_hz = update_frequency_hz
        self.keep_alive_s = keep_alive_s if update_frequency_hz else None
        self.status: Optional[StreamStatus] = None
        self.total_samples = 0
        self.total_lost = 0
        self.error: Optional[Exception] = None
        self._lock = threading.Lock()
        self._data = self._new_chunk()
        self._last_tick: Optional[int] = None   # unwrapped tick of the last sample
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ended = threading.Event()
        self._restarts = 0                     # LNet interface restarts at start (a restart ends the stream)

    def _new_chunk(self) -> StreamData:
        return StreamData(channels={c.name: [] for c in self.channels}, update_frequency_hz=self.update_frequency_hz)

    # ------------------------------------------------------------------ control

    def start(self, prescaler: int, ring_samples: int, auto_prescaler: bool):
        """Send Stream Control start and start the reader thread."""
        keep_alive = 0
        if self.keep_alive_s:
            keep_alive = min(int(self.keep_alive_s * self.update_frequency_hz), 0xFFFFFFFF)
        self.lnet.get_stream_frames()  # frames of an earlier stream
        channels = [(c.address, c.size) for c in self.channels]
        self.status = self.lnet.start_stream(channels, prescaler, ring_samples, auto_prescaler, keep_alive)
        if self.status.sample_size != self.sample_size:
            self.lnet.stop_stream()
            raise RuntimeError(f"stream sample size: device {self.status.sample_size} bytes, "
                               f"expected {self.sample_size}")
        self._restarts = getattr(self.lnet, "interface_restarts", 0)
        self._thread = threading.Thread(target=self._run, name="pyx2cscope-stream", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        """Stop the stream on the device and the reader thread; the final samples stay available."""
        if self._thread is None:
            return
        try:
            if not self._ended.is_set():
                self.status = self.lnet.stop_stream()
                # wait for the final frame, the reader thread decodes it
                self._ended.wait(timeout)
        except (LNetError, OSError, TimeoutError) as error:
            logging.warning("stop stream: %s", error)
        self._stop_event.set()
        self._thread.join(timeout)
        self._thread = None

    @property
    def running(self) -> bool:
        """True until the final stream frame was received or the stream was stopped."""
        return self._thread is not None and not self._ended.is_set()

    def set_prescaler(self, prescaler: int):
        """Change the prescaler of the running stream (0-based, every (prescaler + 1)-th tick)."""
        self.status = self.lnet.set_stream_prescaler(prescaler)

    # ------------------------------------------------------------------ data

    def get_data(self) -> StreamData:
        """Return and remove the samples received since the last call."""
        with self._lock:
            data, self._data = self._data, self._new_chunk()
        return data

    def _run(self):
        interval = self.keep_alive_s / KEEP_ALIVE_REQUESTS if self.keep_alive_s else None
        next_keep_alive = time.monotonic() + interval if interval else None
        while not self._stop_event.is_set():
            try:
                queued = self.lnet.poll_stream()
                for raw in self.lnet.get_stream_frames():
                    self._add(parse_stream_frame(raw))
                if next_keep_alive and time.monotonic() >= next_keep_alive and not self._ended.is_set():
                    self.status = self.lnet.get_stream_status()
                    next_keep_alive = time.monotonic() + interval
                if getattr(self.lnet, "interface_restarts", 0) != self._restarts and not self._ended.is_set():
                    # the connection was re-opened: the device stopped the stream, its final frame is lost
                    self._end(STOP_REASON_HOST_LOST)
                    return
            except (LNetError, OSError, TimeoutError, ValueError) as error:
                logging.error("stream reader: %s", error)
                self.error = error
                self._ended.set()
                return
            if not queued:
                time.sleep(POLL_IDLE_S)

    def _end(self, reason: str):
        """End the stream on the host side without a final frame (e.g. the connection was re-opened)."""
        with self._lock:
            self._data.stopped = True
            self._data.stop_reason = reason
        self._ended.set()

    def _unwrap(self, raw_tick: int) -> int:
        """Return the 32-bit device tick as a tick that keeps counting past 2**32."""
        last = self._last_tick
        if last is None:
            return raw_tick
        tick = last - (last % TICK_WRAP) + raw_tick
        if tick < last - TICK_WRAP // 2:
            tick += TICK_WRAP
        return tick

    def _add(self, frame: StreamFrame):
        with self._lock:
            data = self._data
            if frame.lost:
                data.gaps.append((len(data.ticks), frame.lost))
                data.lost += frame.lost
                self.total_lost += frame.lost
            if frame.stopped:
                data.stopped = True
                if frame.flags & FLAG_HOST_LOST:
                    data.stop_reason = STOP_REASON_HOST_LOST
                elif frame.flags & FLAG_CONFIG_CHANGED:
                    data.stop_reason = STOP_REASON_CONFIG
                else:
                    data.stop_reason = STOP_REASON_HOST
                self._ended.set()
                return
            if frame.sample_count and frame.sample_size != self.sample_size:
                logging.error("stream frame with %d-byte samples, expected %d", frame.sample_size, self.sample_size)
                return
            first = self._unwrap(frame.timestamp)
            step = frame.prescaler + 1
            values = [data.channels[c.name] for c in self.channels]
            raw = frame.data
            pos = 0
            for i in range(frame.sample_count):
                data.ticks.append(first + i * step)
                for channel, column in zip(self.channels, values):
                    column.append(channel.convert(raw[pos:pos + channel.size]))
                    pos += channel.size
            if frame.sample_count:
                self._last_tick = first + (frame.sample_count - 1) * step
            self.total_samples += frame.sample_count
            excess = len(data.ticks) - MAX_BUFFERED_SAMPLES
            if excess > 0:
                del data.ticks[:excess]
                for column in values:
                    del column[:excess]
                data.gaps = [(i - excess, n) for i, n in data.gaps if i >= excess]
                logging.warning("stream: %d samples dropped, call get_stream_data() more often", excess)
