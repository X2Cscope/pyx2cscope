"""Tests for the stream recorder of the app (pyx2cscope.app.recorder)."""


import numpy as np

from pyx2cscope.app.recorder import OVERVIEW_MAX_BUCKETS, StreamRecorder

RATE = 1000.0
CHUNK = 100
PEAK = 50.0
LOST = 7
SECONDS_KEPT = 2.0
PEAK_CHUNK = 150


def chunk(start_tick, n=CHUNK, gap=None):
    """Return times and values (sine on 'a', ramp on 'b') of n samples."""
    t = (np.arange(start_tick, start_tick + n)) / RATE
    return t, {"a": np.sin(2 * np.pi * t), "b": t.copy()}, [gap] if gap else []


# ------------------------------------------------------------------ recorder


def test_recorder_window_and_overview_keep_peaks():
    """Min/max reduction keeps a single-sample peak in the window and in the overview."""
    r = StreamRecorder(["a", "b"], max_duration_s=None)
    for k in range(200):
        t, v, g = chunk(k * CHUNK)
        if k == PEAK_CHUNK:
            v["a"][13] = PEAK
        r.append(t, v, g)
    assert len(r) == 200 * CHUNK
    full = r.window(r.t_start, r.t_end, max_points=500)
    assert len(full.x) <= 500 + 2 and full.y["a"].max() == PEAK
    ov = r.overview()
    assert ov.y["a"].max() == PEAK and len(ov.x) <= 2 * OVERVIEW_MAX_BUCKETS + 2 * CHUNK
    assert np.all(np.diff(ov.x) >= 0)


def test_recorder_gaps_break_lines():
    """A gap ends the line before its first sample, in raw and reduced windows and in the overview."""
    r = StreamRecorder(["a", "b"])
    r.append(*chunk(0))
    r.append(*chunk(CHUNK + LOST, gap=(0, LOST)))
    assert r.total_lost == LOST
    raw = r.window(0, 1)
    assert raw.connect[CHUNK - 1] == 0 and raw.connect.sum() == len(raw.x) - 1
    assert raw.gaps.tolist() == [(CHUNK + LOST) / RATE]
    reduced = r.window(0, 1, max_points=20)
    assert (reduced.connect == 0).sum() == 1
    assert r.overview().gaps.tolist() == [(CHUNK + LOST) / RATE]


def test_recorder_drops_oldest_beyond_limit():
    """Samples older than max_duration_s are dropped; gaps in the dropped part go with them."""
    r = StreamRecorder(["a", "b"], max_duration_s=SECONDS_KEPT)
    r.append(*chunk(0, gap=None))
    r.append(*chunk(CHUNK + LOST, gap=(0, LOST)))
    for k in range(2, 60):
        r.append(*chunk(k * CHUNK + LOST))
    assert r.t_end - r.t_start <= SECONDS_KEPT * 1.06
    assert r.dropped > 0 and len(r.overview().gaps) == 0
    t, values = r.arrays()
    assert len(t) == len(r) and np.array_equal(values["b"], t.astype(np.float32))
