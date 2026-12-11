"""Scope streaming: collects the stream samples and sends them to the clients as binary messages.

Binary message (little-endian), topic ``stream``::

    magic  4 bytes  b"XST1"
    seq    uint32   message number since the stream started
    n      uint32   samples in this message
    nch    uint32   channels (order of ``stream_state.channels``)
    ngaps  uint32   gaps in this message
    pad    uint32   0 (keeps the float64 arrays 8-byte aligned)
    gaps   ngaps x (uint32 index, uint32 lost)   ``lost`` samples are missing before sample ``index``
    time   n x float64                         seconds since the start of the stream
    values nch x n x float64                   channel after channel

The backend also records the stream (:class:`~pyx2cscope.app.recorder.StreamRecorder`), so a
recording can be exported to a file on the machine that runs pyX2Cscope.
"""

import logging
import struct
import threading
import time
from typing import Any, Dict, List, Optional

from mchplnet.errors import LNetDeviceError
from pyx2cscope.app.device import Device, NotConnectedError

ERROR_FORMAT = 0x14

STREAM_MAGIC = b"XST1"
HEADER = struct.Struct("<4sIIIII")
GAP = struct.Struct("<II")
PUMP_S = 0.05
STATUS_PERIOD_S = 0.5
DEFAULT_MAX_RECORD_S = 600.0


def encode_stream_message(seq: int, time_s: List[float], channels: List[List[float]], gaps) -> bytes:
    """Return one binary stream message.

    Args:
        seq: Message number.
        time_s: Sample times in seconds.
        channels: Values per channel, each as long as ``time_s``.
        gaps: ``(index, lost)`` pairs.
    """
    n = len(time_s)
    parts = [HEADER.pack(STREAM_MAGIC, seq, n, len(channels), len(gaps), 0)]
    parts += [GAP.pack(int(i), int(lost)) for i, lost in gaps]
    parts.append(struct.pack(f"<{n}d", *time_s))
    for values in channels:
        parts.append(struct.pack(f"<{n}d", *(float(v) for v in values)))
    return b"".join(parts)


def decode_stream_message(data: bytes) -> Dict[str, Any]:
    """Decode a binary stream message (the inverse of :func:`encode_stream_message`, used by tests).

    Args:
        data: The message.

    Raises:
        ValueError: If the magic is wrong.
    """
    magic, seq, n, nch, ngaps, _ = HEADER.unpack_from(data, 0)
    if magic != STREAM_MAGIC:
        raise ValueError("not a stream message")
    pos = HEADER.size
    gaps = [GAP.unpack_from(data, pos + i * GAP.size) for i in range(ngaps)]
    pos += ngaps * GAP.size
    time_s = list(struct.unpack_from(f"<{n}d", data, pos))
    pos += 8 * n
    channels = []
    for _ in range(nch):
        channels.append(list(struct.unpack_from(f"<{n}d", data, pos)))
        pos += 8 * n
    return {"seq": seq, "time": time_s, "channels": channels, "gaps": gaps}


class StreamService:
    """Starts and stops the stream and pumps its samples to the clients."""

    def __init__(self, device: Device):
        """Create an idle stream service.

        Args:
            device: The target connection.
        """
        self.device = device
        self.update_frequency_hz = 20_000.0
        self.max_record_s: Optional[float] = DEFAULT_MAX_RECORD_S
        self.channels: List[str] = []
        self.sfr: List[bool] = []
        self.recorder = None
        self.running = False
        self.stop_reason: Optional[str] = None
        self.samples = 0
        self.lost = 0
        self.settings: Dict[str, Any] = {"stream_sample_time": 1, "auto_stream_sample_time": True}
        self._stream = None
        self._seq = 0
        self._started_at = 0.0
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        device.on_disconnect(self._on_disconnect)

    def status(self) -> Dict[str, Any]:
        """Return the stream state for the GUI."""
        # the sample factor in effect: the device raises it in auto mode (from the latest stream frame)
        prescaler = getattr(self._stream, "prescaler", None)
        if prescaler is None:
            prescaler = getattr(getattr(self._stream, "status", None), "prescaler", None)
        elapsed = time.monotonic() - self._started_at if self.running else 0.0
        return {
            "running": self.running, "channels": self.channels, "sfr": self.sfr, "samples": self.samples,
            "lost": self.lost, "stop_reason": self.stop_reason, "supported": self.device.streaming_supported(),
            "stream_sample_time": (prescaler + 1) if prescaler is not None else self.settings["stream_sample_time"],
            "auto_stream_sample_time": self.settings["auto_stream_sample_time"],
            "update_frequency_hz": self.update_frequency_hz,
            "rate": self.samples / elapsed if elapsed > 0 else 0.0,
            "recorded": len(self.recorder) if self.recorder is not None else 0,
        }

    def _publish_state(self):
        self.device.bus.publish("stream_state", self.status())

    def start(self, channels: List[Dict[str, Any]], stream_sample_time: int = 1, auto_stream_sample_time: bool = True):
        """Start streaming.

        Args:
            channels: ``[{"name": ..., "sfr": False}, ...]``, 1 to 8 variables.
            stream_sample_time: Stream every n-th X2Cscope_Update() call.
            auto_stream_sample_time: Let the device raise the sample time while samples are lost.

        Raises:
            NotConnectedError: If not connected.
            RuntimeError: If the firmware cannot stream.
            ValueError: If the channels are invalid.
        """
        from pyx2cscope.app.recorder import StreamRecorder

        self.stop()
        names = [c["name"] for c in channels]
        sfr = [bool(c.get("sfr", False)) for c in channels]
        variables = [self.device.variable(n, s) for n, s in zip(names, sfr)]
        with self.device.use() as x2cscope:
            try:
                self._stream = x2cscope.start_stream(
                    variables, stream_sample_time=max(1, int(stream_sample_time)),
                    update_frequency_hz=self.update_frequency_hz, auto_stream_sample_time=bool(auto_stream_sample_time))
            except LNetDeviceError as e:
                if e.error_id == ERROR_FORMAT:
                    # a firmware with the X2Cscope library of the earlier streaming draft (own channel list)
                    raise RuntimeError("the firmware refused the stream start (format error 0x14): its X2Cscope "
                                       "library uses an earlier streaming protocol. Build the firmware with the "
                                       "current X2Cscope library.") from e
                raise
        self.settings = {"stream_sample_time": max(1, int(stream_sample_time)),
                         "auto_stream_sample_time": bool(auto_stream_sample_time)}
        self.channels, self.sfr = names, sfr
        self.recorder = StreamRecorder(names, self.max_record_s)
        self.samples = self.lost = self._seq = 0
        self.stop_reason = None
        self.running = True
        self._started_at = time.monotonic()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="pyx2cscope-stream", daemon=True)
        self._thread.start()
        self._publish_state()

    def load(self, channels: List[Dict[str, Any]], stream_sample_time: int = 1, auto_stream_sample_time: bool = True):
        """Replace the stream channels and settings (a new session); the old recording is dropped.

        Args:
            channels: ``[{"name": ..., "sfr": False}, ...]``.
            stream_sample_time: Stream every n-th X2Cscope_Update() call.
            auto_stream_sample_time: Let the device raise the sample time while samples are lost.
        """
        self.stop()
        self.channels = [str(c["name"]) for c in channels]
        self.sfr = [bool(c.get("sfr", False)) for c in channels]
        self.settings = {"stream_sample_time": max(1, int(stream_sample_time)),
                         "auto_stream_sample_time": bool(auto_stream_sample_time)}
        self.recorder = None
        self.samples = self.lost = self._seq = 0
        self.stop_reason = None
        self._publish_state()

    def stop(self):
        """Stop the stream (the recording is kept until the next start)."""
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=3)
        self._thread = None
        if self.running:
            try:
                with self.device.use() as x2cscope:
                    x2cscope.stop_stream()
                    self._forward(x2cscope.get_stream_data())
            except NotConnectedError:
                pass
            self.running = False
            self.stop_reason = self.stop_reason or "stopped"
            self._publish_state()

    def _on_disconnect(self):
        self._stop.set()
        if self.running:
            self.running = False
            self.stop_reason = "disconnected"
            try:
                self.device.x2cscope.stop_stream()
            except Exception:  # noqa: BLE001
                logging.exception("stop_stream on disconnect failed")
            self._publish_state()

    def _run(self):
        last_status = 0.0
        while not self._stop.is_set():
            try:
                with self.device.use() as x2cscope:
                    data = x2cscope.get_stream_data()
            except NotConnectedError:
                break
            except Exception as e:  # noqa: BLE001
                logging.exception("stream pump failed")
                self.device.bus.publish("error", {"source": "stream", "message": str(e)})
                break
            self._forward(data)
            if data.stopped:
                self.running = False
                self.stop_reason = data.stop_reason or "stopped by the device"
                self._publish_state()
                return
            now = time.monotonic()
            if now - last_status >= STATUS_PERIOD_S:
                last_status = now
                self._publish_state()
            self._stop.wait(PUMP_S)

    def _forward(self, data):
        n = len(data.ticks)
        if not n:
            return
        time_s = data.time
        values = [data.channels.get(name, [0.0] * n) for name in self.channels]
        self.samples += n
        self.lost += int(data.lost)
        if self.recorder is not None:
            self.recorder.append(time_s, dict(zip(self.channels, values)), data.gaps)
        self._seq += 1
        self.device.bus.publish("stream", encode_stream_message(self._seq, time_s, values, data.gaps))

    def export(self, path: str, fmt: str = "csv", t0: Optional[float] = None, t1: Optional[float] = None,
               scale: Optional[Dict[str, tuple]] = None) -> int:
        """Write the recording (or the time range t0 … t1) as CSV or MATLAB script.

        Args:
            path: The file to write.
            fmt: ``"csv"`` or ``"m"``.
            t0: First time (s) to write; None = from the start.
            t1: Last time (s) to write; None = to the end.
            scale: ``{channel: (gain, offset)}`` applied to the values (as in the plot).

        Returns:
            int: The number of samples written.

        Raises:
            RuntimeError: If there is no recording.
        """
        from pyx2cscope.app.export import write_table

        if self.recorder is None or not len(self.recorder):
            raise RuntimeError("nothing recorded")
        t, values = self.recorder.arrays()
        i0 = 0 if t0 is None else int(t.searchsorted(t0, "left"))
        i1 = len(t) if t1 is None else int(t.searchsorted(t1, "right"))
        scale = scale or {}
        columns = {}
        for c in self.channels:
            gain, offset = scale.get(c, (1.0, 0.0))
            columns[c] = (values[c][i0:i1] * gain + offset).tolist()
        return write_table(path, t[i0:i1].tolist(), columns, fmt, "stream recording (Roll)")

    def export_csv(self, path: str) -> int:
        """Write the whole recording to a CSV file (unscaled); kept for scripts that call it."""
        return self.export(path, "csv")
