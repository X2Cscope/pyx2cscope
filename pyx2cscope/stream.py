"""Scope streaming: continuous sampling of scope channels (firmware with X2CSCOPE_STREAMING 1 in X2Cscope.c).

The firmware samples the scope channels in X2Cscope_Update() and pushes them as stream frames; the
scope either captures or streams. The ring on the device is the whole scope buffer by default, so it
bridges pauses of the link. A reader thread drains the link, decodes the samples and keeps the device's
keep-alive running; the caller collects the samples with :meth:`ScopeStream.get_data`.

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
    MAX_PRESCALER,
    RING_WHOLE_ARRAY,
    STOP_REASON_CONFIG,  # noqa: F401 (re-exported, a value of StreamData.stop_reason)
    STOP_REASON_HOST,  # noqa: F401 (re-exported, a value of StreamData.stop_reason)
    STOP_REASON_HOST_LOST,
    StreamFrame,
    StreamStatus,
    parse_stream_frame,
    unwrap_timestamp,
)
from mchplnet.services.scope import ScopeSetup

POLL_IDLE_S = 0.002                 # reader thread pause when nothing is buffered
KEEP_ALIVE_REQUESTS = 3             # keep-alive requests per keep-alive period
MAX_BUFFERED_SAMPLES = 2_000_000    # samples kept until get_data() is called; older ones are dropped

# host-side automatic sample factor (doc/scope_streaming.md §8.4)
AUTO_WINDOW_S = 1.0                 # losses are evaluated over this time
AUTO_MIN_SAMPLES = 50               # ... with at least this many due samples
AUTO_LOSS_LIMIT = 0.005             # more than 0.5 % lost: the link is too slow, raise the factor
AUTO_MARGIN = 1.10                  # the new factor leaves 10 % headroom over the measured need
AUTO_STALL_S = 0.3                  # no frame for this long in a window: a stall (e.g. TCP), not a slow link
AUTO_DECREASE_S = 10.0              # lossless this long: try the factor the measured link allows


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
        # prescaler in effect (sample factor - 1), from the latest stream frame
        self.prescaler: Optional[int] = None
        self.auto = False                      # host-side automatic sample factor (§8.4)
        self.min_prescaler = 0                 # auto never goes below the start value
        self._need: Optional[float] = None     # sample factor the link needs (measured when samples were lost)
        self._win = [0, 0]                     # received, lost samples in the current window
        self._win_start = 0.0
        self._win_stall = False
        self._last_frame_at = 0.0
        self._lossless_since = 0.0
        self._pending_prescaler: Optional[int] = None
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

    def start(self, prescaler: int, ring_samples: int = RING_WHOLE_ARRAY, auto_prescaler: bool = True,
              scope_setup: Optional[ScopeSetup] = None):
        """Set the scope channels to the stream channels, send Stream Control start, start the reader thread.

        Args:
            prescaler: Sample every (prescaler + 1)-th X2Cscope_Update() call.
            ring_samples: Ring size on the device in samples; 0 = the whole scope buffer.
            auto_prescaler: Raise the prescaler while the link loses samples, lower it when it has room again
                (done here on the host: the reader thread measures the losses, section 8.4 of the spec).
            scope_setup: The stream channels as scope configuration, saved with scope state idle before the start.
        """
        keep_alive = 0
        if self.keep_alive_s:
            keep_alive = min(int(self.keep_alive_s * self.update_frequency_hz), 0xFFFFFFFF)
        self.lnet.get_stream_frames()  # frames of an earlier stream
        self.auto = bool(auto_prescaler)
        self.min_prescaler = prescaler
        self._win_start = self._last_frame_at = self._lossless_since = time.monotonic()
        self.status = self.lnet.start_stream(prescaler, ring_samples, False, keep_alive, scope_setup=scope_setup)
        self.prescaler = self.status.prescaler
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
                frames = self.lnet.get_stream_frames()
                now = time.monotonic()
                if frames:
                    if now - self._last_frame_at > AUTO_STALL_S:
                        self._win_stall = True      # the link paused: its losses say nothing about the rate
                    self._last_frame_at = now
                for raw in frames:
                    self._add(parse_stream_frame(raw))
                if self.auto and not self._ended.is_set():
                    self._adjust(now)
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

    def _adjust(self, now: float):
        """Host-side automatic sample factor, evaluated once per AUTO_WINDOW_S (reader thread).

        Losses while frames keep arriving mean the link is too slow: the factor jumps to what the link
        needs (factor × due / received, plus AUTO_MARGIN), in one step. Windows with a stall (no frame for
        AUTO_STALL_S, e.g. a TCP retransmission) are skipped: the whole-array ring bridges those. After
        AUTO_DECREASE_S without losses, the factor goes down to the measured need again (never below the
        start value).
        """
        if self._pending_prescaler is not None:
            if self.prescaler != self._pending_prescaler:
                return                                  # wait until the device applied the last change
            self._pending_prescaler = None
            self._restart_window(now)
            return
        if now - self._win_start < AUTO_WINDOW_S or self.prescaler is None:
            return
        received, lost = self._win
        stall = self._win_stall
        self._restart_window(now)
        factor = self.prescaler + 1
        if stall:
            return
        if lost and received + lost >= AUTO_MIN_SAMPLES and lost > AUTO_LOSS_LIMIT * (received + lost):
            need = factor * (received + lost) / max(received, 1)
            self._need = need
            self._lossless_since = now
            self._set_factor(int(need * AUTO_MARGIN + 0.999), now)
        elif lost:
            self._lossless_since = now
        elif self._need is not None and now - self._lossless_since >= AUTO_DECREASE_S:
            self._lossless_since = now
            target = int(self._need * AUTO_MARGIN + 0.999)
            if target < factor:
                self._set_factor(target, now)

    def _set_factor(self, factor: int, now: float):
        prescaler = max(self.min_prescaler, min(MAX_PRESCALER, factor - 1))
        if prescaler == self.prescaler:
            return
        try:
            self.status = self.lnet.set_stream_prescaler(prescaler)
        except (LNetError, OSError, TimeoutError) as error:
            logging.warning("stream: could not set the sample factor: %s", error)
            return
        logging.info("stream: sample factor %d -> %d (link)", self.prescaler + 1, prescaler + 1)
        self._pending_prescaler = prescaler
        self._restart_window(now)

    def _restart_window(self, now: float):
        with self._lock:
            self._win = [0, 0]
        self._win_start = now
        self._win_stall = False

    def _end(self, reason: str):
        """End the stream on the host side without a final frame (e.g. the connection was re-opened)."""
        with self._lock:
            self._data.stopped = True
            self._data.stop_reason = reason
        self._ended.set()

    def _add(self, frame: StreamFrame):
        with self._lock:
            data = self._data
            if frame.lost:
                data.gaps.append((len(data.ticks), frame.lost))
                data.lost += frame.lost
                self.total_lost += frame.lost
            self._win[0] += frame.sample_count
            self._win[1] += frame.lost
            if frame.stopped:
                data.stopped = True
                data.stop_reason = frame.stop_reason
                self._ended.set()
                return
            if frame.sample_count and frame.sample_size != self.sample_size:
                logging.error("stream frame with %d-byte samples, expected %d", frame.sample_size, self.sample_size)
                return
            self.prescaler = frame.prescaler          # changed by set_prescaler() or the host-side auto factor
            first = unwrap_timestamp(frame.timestamp, self._last_tick)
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
