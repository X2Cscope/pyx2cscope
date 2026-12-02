"""Recording buffer for scope streaming, independent of the GUI toolkit (uses numpy).

Keeps the streamed samples of a recording, drops the oldest beyond a time limit, and gives the data
for the two plots of a stream view:

- :meth:`StreamRecorder.window`: a time window, reduced to at most two points (min and max) per pixel,
  so short peaks stay visible;
- :meth:`StreamRecorder.overview`: the whole recording, coarse, from a min/max summary that is updated
  while samples arrive and holds at most ``OVERVIEW_MAX_BUCKETS`` buckets.

Both return a ``connect`` array that breaks the lines at gaps (samples lost on the link).
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

OVERVIEW_MAX_BUCKETS = 4096
OVERVIEW_FIRST_BUCKET = 16          # samples per overview bucket at the start (doubles as needed)
INITIAL_CAPACITY = 1 << 16
TRIM_SLACK = 0.05                   # trim when the recording is 5 % longer than the limit
GROWTH = 2


@dataclass
class PlotData:
    """Data for one plot: x and one y array per channel, and where to draw the line segments."""

    x: np.ndarray
    y: Dict[str, np.ndarray]
    connect: np.ndarray             # connect[i] == 0: no line from point i to point i + 1
    gaps: np.ndarray                # times of the gaps (first sample after the gap)


def _min_max_pairs(values: np.ndarray, bucket: int) -> np.ndarray:
    """Return min and max of every bucket of `values`, interleaved (len = 2 * buckets)."""
    count = len(values) // bucket
    if count == 0:
        return np.empty(0, dtype=values.dtype)
    blocks = values[: count * bucket].reshape(count, bucket)
    out = np.empty(2 * count, dtype=values.dtype)
    out[0::2] = np.nanmin(blocks, axis=1) if np.isnan(blocks).any() else blocks.min(axis=1)
    out[1::2] = np.nanmax(blocks, axis=1) if np.isnan(blocks).any() else blocks.max(axis=1)
    return out


class StreamRecorder:
    """Samples of one recording: time in seconds, values per channel, gaps."""

    def __init__(self, channels: Sequence[str], max_duration_s: Optional[float] = 600.0):
        """Create an empty recording.

        Args:
            channels: Channel names, in display order.
            max_duration_s: Keep at most this many seconds; older samples are dropped. None = unlimited.
        """
        self.channels = list(channels)
        self.max_duration_s = max_duration_s
        self._capacity = INITIAL_CAPACITY
        self._t = np.empty(self._capacity, dtype=np.float64)
        self._v = {c: np.empty(self._capacity, dtype=np.float32) for c in self.channels}
        self._start = 0                # first valid index
        self._end = 0                  # one past the last valid index
        self._gap_index = np.empty(0, dtype=np.int64)   # absolute sample index after each gap
        self._gap_lost = np.empty(0, dtype=np.int64)
        self._abs_start = 0            # absolute index of self._start
        self.total_lost = 0
        self.dropped = 0               # samples dropped because of max_duration_s
        self._reset_overview()

    # ------------------------------------------------------------------ data in

    def __len__(self) -> int:
        """Number of samples in the recording."""
        return self._end - self._start

    @property
    def t_start(self) -> float:
        """Time of the first sample (0 if empty)."""
        return float(self._t[self._start]) if len(self) else 0.0

    @property
    def t_end(self) -> float:
        """Time of the last sample (0 if empty)."""
        return float(self._t[self._end - 1]) if len(self) else 0.0

    def append(self, time_s: Sequence[float], values: Dict[str, Sequence[float]],
               gaps: Sequence[Tuple[int, int]] = ()):
        """Add samples.

        Args:
            time_s: Time of every sample in seconds, increasing.
            values: Values per channel, one per time.
            gaps: ``(index, lost)``: ``lost`` samples are missing before ``time_s[index]``.
        """
        n = len(time_s)
        if n == 0:
            return
        self._reserve(n)
        abs_first = self._abs_start + len(self)
        self._t[self._end:self._end + n] = time_s
        for c in self.channels:
            self._v[c][self._end:self._end + n] = values[c]
        self._end += n
        if gaps:
            idx = np.array([abs_first + i for i, _ in gaps], dtype=np.int64)
            lost = np.array([n_lost for _, n_lost in gaps], dtype=np.int64)
            self._gap_index = np.concatenate([self._gap_index, idx])
            self._gap_lost = np.concatenate([self._gap_lost, lost])
            self.total_lost += int(lost.sum())
        self._trim()
        self._update_overview()

    def clear(self):
        """Remove all samples."""
        self.__init__(self.channels, self.max_duration_s)

    def _reserve(self, n: int):
        if self._end + n <= self._capacity:
            return
        used = len(self)
        if self._start and used + n <= self._capacity:
            self._compact()
            return
        capacity = self._capacity
        while capacity < used + n:
            capacity *= GROWTH
        t = np.empty(capacity, dtype=np.float64)
        t[:used] = self._t[self._start:self._end]
        self._t = t
        for c in self.channels:
            v = np.empty(capacity, dtype=np.float32)
            v[:used] = self._v[c][self._start:self._end]
            self._v[c] = v
        self._capacity, self._start, self._end = capacity, 0, used

    def _compact(self):
        used = len(self)
        self._t[:used] = self._t[self._start:self._end]
        for c in self.channels:
            self._v[c][:used] = self._v[c][self._start:self._end]
        self._start, self._end = 0, used

    def _trim(self):
        if not self.max_duration_s or len(self) < 2:  # noqa: PLR2004
            return
        if self.t_end - self.t_start <= self.max_duration_s * (1 + TRIM_SLACK):
            return
        cut = self._start + int(np.searchsorted(self._t[self._start:self._end], self.t_end - self.max_duration_s))
        removed = cut - self._start
        self._start = cut
        self._abs_start += removed
        self.dropped += removed
        keep = self._gap_index >= self._abs_start
        self._gap_index, self._gap_lost = self._gap_index[keep], self._gap_lost[keep]
        self._reset_overview()

    # ------------------------------------------------------------------ overview summary

    def _reset_overview(self):
        self._ov_bucket = OVERVIEW_FIRST_BUCKET
        self._ov_done = 0               # samples (from self._start) summarised in buckets
        self._ov_t: List[np.ndarray] = []
        self._ov_mm: Dict[str, List[np.ndarray]] = {c: [] for c in self.channels}
        self._ov_count = 0

    def _update_overview(self):
        """Summarise the new complete buckets; halve the resolution when there are too many."""
        if self._ov_done > len(self):   # after a trim the summary is rebuilt from the start
            self._reset_overview()
        start = self._start + self._ov_done
        count = (self._end - start) // self._ov_bucket
        if count:
            stop = start + count * self._ov_bucket
            self._ov_t.append(self._t[start:stop:self._ov_bucket].copy())
            for c in self.channels:
                self._ov_mm[c].append(_min_max_pairs(self._v[c][start:stop], self._ov_bucket))
            self._ov_done += count * self._ov_bucket
            self._ov_count += count
        while self._ov_count > OVERVIEW_MAX_BUCKETS:
            self._merge_overview()

    def _merge_overview(self):
        t = np.concatenate(self._ov_t)
        pairs = len(t) // 2
        self._ov_t = [t[: 2 * pairs: 2]]
        for c in self.channels:
            mm = np.concatenate(self._ov_mm[c])[: 4 * pairs].reshape(pairs, 4)
            merged = np.empty(2 * pairs, dtype=mm.dtype)
            merged[0::2] = mm[:, 0::2].min(axis=1)
            merged[1::2] = mm[:, 1::2].max(axis=1)
            self._ov_mm[c] = [merged]
        # samples of an odd last bucket are summarised again at the new bucket size
        self._ov_done = 2 * pairs * self._ov_bucket
        self._ov_bucket *= 2
        self._ov_count = pairs

    # ------------------------------------------------------------------ data out

    def _gap_times(self, t0: float, t1: float) -> np.ndarray:
        local = self._gap_index - self._abs_start + self._start
        times = self._t[local] if len(local) else np.empty(0)
        return times[(times >= t0) & (times <= t1)]

    def overview(self) -> PlotData:
        """Return the whole recording, coarse (2 points per bucket plus the samples not yet summarised)."""
        tail_t = self._t[self._start + self._ov_done:self._end]
        if self._ov_count:
            bucket_t = np.concatenate(self._ov_t)
            x = np.concatenate([np.repeat(bucket_t, 2), tail_t])
        else:
            x = tail_t.copy()
        y = {}
        for c in self.channels:
            tail = self._v[c][self._start + self._ov_done:self._end]
            y[c] = np.concatenate(self._ov_mm[c] + [tail]) if self._ov_count else tail.astype(np.float32)
        connect = np.ones(len(x), dtype=np.int32)
        gaps = self._gap_times(self.t_start, self.t_end)
        if len(gaps) and len(x):
            before = np.searchsorted(x, gaps) - 1
            connect[before[before >= 0]] = 0
        return PlotData(x, y, connect, gaps)

    def window(self, t0: float, t1: float, max_points: int = 2000) -> PlotData:
        """Return the samples between t0 and t1, reduced to about max_points points per channel."""
        t = self._t[self._start:self._end]
        i0 = int(np.searchsorted(t, t0, side="left"))
        i1 = int(np.searchsorted(t, t1, side="right"))
        i0, i1 = max(0, i0 - 1), min(len(t), i1 + 1)   # one sample outside, so lines reach the edges
        n = i1 - i0
        bucket = max(1, -(-n // max(1, max_points // 2))) if n > max_points else 1
        y = {}
        if bucket == 1:
            x = t[i0:i1].copy()
            for c in self.channels:
                y[c] = self._v[c][self._start + i0:self._start + i1].copy()
        else:
            count = n // bucket
            stop = i0 + count * bucket
            x = np.repeat(t[i0:stop:bucket], 2)
            for c in self.channels:
                y[c] = _min_max_pairs(self._v[c][self._start + i0:self._start + stop], bucket)
        connect = np.ones(len(x), dtype=np.int32)
        local = self._gap_index - self._abs_start - i0       # gap sample index inside the window
        local = local[(local > 0) & (local < n)]
        if len(local):
            point = (local // bucket) * (1 if bucket == 1 else 2)   # first point of the gap's bucket
            point = point[(point > 0) & (point <= len(x) - 1)]
            connect[point - 1] = 0
        gaps = self._gap_times(float(t[i0]) if n else t0, float(t[i1 - 1]) if n else t1)
        return PlotData(x, y, connect, gaps)

    def arrays(self) -> Tuple[np.ndarray, Dict[str, np.ndarray]]:
        """Return copies of all samples: time and values per channel (for export)."""
        t = self._t[self._start:self._end].copy()
        return t, {c: self._v[c][self._start:self._end].copy() for c in self.channels}
