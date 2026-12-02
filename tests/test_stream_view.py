"""Tests for the stream recorder and the Qt Stream tab (no hardware: a fake X2CScope streams samples)."""

import csv
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from pyx2cscope.gui.stream_recorder import OVERVIEW_MAX_BUCKETS, StreamRecorder
from pyx2cscope.stream import StreamData

RATE = 1000.0
CHUNK = 100
PEAK = 50.0
LOST = 7
SECONDS_KEPT = 2.0
WINDOW_S = 0.5
PEAK_CHUNK = 150
FACTOR = 5
RAISED_PRESCALER = 7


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


# ------------------------------------------------------------------ Qt tab


class FakeScope:
    """X2CScope stand-in that streams a ramp, CHUNK samples per get_stream_data() call."""

    def __init__(self):
        """Create a fake that supports streaming."""
        self.tick = 0
        self.streaming = False
        self.channels = []
        self.stream = SimpleNamespace(status=SimpleNamespace(prescaler=0), error=None)
        self.lost_next = 0

    def supports_streaming(self):
        """Streaming firmware."""
        return True

    def get_variable(self, name, sfr=False):
        """Any name exists."""
        return SimpleNamespace(info=SimpleNamespace(name=name))

    def clear_all_scope_channel(self):
        """Forget channels."""
        self.channels = []

    def add_scope_channel(self, variable):
        """Remember the channel."""
        self.channels.append(variable.info.name)

    def start_stream(self, variables, **kwargs):
        """Start the fake stream."""
        self.started_with = variables
        self.stream_channels = [v.info.name for v in variables]
        self.kwargs = kwargs
        self.streaming = True
        return self.stream

    def stop_stream(self):
        """Stop it."""
        self.streaming = False

    def is_streaming(self):
        """Running?"""
        return self.streaming

    def get_stream_data(self):
        """Next CHUNK samples (a gap of lost_next samples before them)."""
        if not self.streaming:
            return StreamData(channels={c: [] for c in self.stream_channels}, stopped=True,
                              stop_reason="stopped by the host")
        lost, self.lost_next = self.lost_next, 0
        self.tick += lost
        ticks = list(range(self.tick, self.tick + CHUNK))
        self.tick += CHUNK
        return StreamData(ticks=ticks, channels={c: [float(x) for x in ticks] for c in self.stream_channels},
                          gaps=[(0, lost)] if lost else [], lost=lost, update_frequency_hz=RATE)


@pytest.fixture
def tab(qt_app):
    """A Stream tab connected to the fake scope, with two variables selected."""
    from pyx2cscope.gui.qt.tabs.stream_view_tab import StreamViewTab

    scope = FakeScope()
    app_state = MagicMock()
    app_state.x2cscope = scope
    app_state.get_sfr_list.return_value = []
    widget = StreamViewTab(app_state)
    widget.resize(1000, 700)
    widget.on_connection_changed(True)
    widget._var_edits[0].setText("motor.speed")
    widget._var_edits[2].setText("motor.current")
    widget._window_s.setValue(WINDOW_S)
    widget.scope = scope
    yield widget
    widget._timer.stop()


def pump(tab, count):
    """Run the refresh as the timer would."""
    for _ in range(count):
        tab._refresh()


def test_start_streams_selected_channels(tab):
    """Start adds the selected channels and passes the tab settings to start_stream()."""
    tab._auto_sample_time.setChecked(False)
    tab._sample_time.setValue(FACTOR)
    tab._update_hz.setValue(int(RATE))
    tab._on_start_clicked()
    assert tab.is_streaming and tab.scope.stream_channels == ["motor.speed", "motor.current"]
    assert tab.scope.kwargs["stream_sample_time"] == FACTOR and tab.scope.kwargs["update_frequency_hz"] == RATE
    pump(tab, 20)
    assert len(tab._recorder) == 20 * CHUNK
    tab._on_start_clicked()
    assert not tab.is_streaming


def test_follow_shows_newest_window(tab):
    """With Follow, the region and the detail plot end at the newest sample."""
    tab._on_start_clicked()
    pump(tab, 30)
    t0, t1 = tab._region.getRegion()
    assert t1 == pytest.approx(tab._recorder.t_end) and t1 - t0 == pytest.approx(WINDOW_S)
    x0, x1 = tab._detail.getViewBox().viewRange()[0]
    assert (x0, x1) == pytest.approx((t0, t1))
    x, _y = tab._curves["motor.speed"].getData()
    assert x[-1] == pytest.approx(tab._recorder.t_end)


def test_dragging_region_shows_past_while_recording(tab):
    """Moving the region turns Follow off; the window stays in the past while samples keep arriving."""
    tab._on_start_clicked()
    pump(tab, 30)
    tab._region.setRegion((0.5, 1.0))          # as a user drag
    assert not tab._follow and not tab._follow_box.isChecked()
    pump(tab, 10)
    assert tab._region.getRegion() == pytest.approx((0.5, 1.0))
    x, y = tab._curves["motor.speed"].getData()
    assert x[0] <= 0.5 + 1 / RATE and x[-1] >= 1.0 - 1 / RATE and len(tab._recorder) == 40 * CHUNK
    assert y[-1] == pytest.approx(x[-1] * RATE)
    tab._follow_box.setChecked(True)
    assert tab._region.getRegion()[1] == pytest.approx(tab._recorder.t_end)


def test_zoom_in_detail_moves_region(tab):
    """Zooming/panning the detail plot moves the overview region and sets the window width."""
    tab._on_start_clicked()
    pump(tab, 30)
    tab._detail.setXRange(1.0, 1.2, padding=0)   # as a user zoom
    assert not tab._follow
    assert tab._region.getRegion() == pytest.approx((1.0, 1.2))
    assert tab._window_s.value() == pytest.approx(0.2)


def test_gaps_are_marked(tab):
    """Lost samples show as a mark in the overview and the status line counts them."""
    tab._on_start_clicked()
    pump(tab, 5)
    tab.scope.lost_next = LOST
    pump(tab, 5)
    tab._draw_overview()
    xs, _ys = tab._gap_marks.getData()
    assert len(xs) == 1 and xs[0] == pytest.approx((5 * CHUNK + LOST) / RATE)
    assert f"lost {LOST}" in tab._status.text()


def test_stream_end_is_shown(tab):
    """A stream that ends on the device stops the tab and shows the reason."""
    tab._on_start_clicked()
    pump(tab, 3)
    tab.scope.streaming = False
    pump(tab, 1)
    assert not tab.is_streaming and "stopped by the host" in tab._status.text()


def test_export_csv(tab, tmp_path):
    """Export writes time and raw values of all channels."""
    tab._on_start_clicked()
    pump(tab, 3)
    tab._on_start_clicked()
    path = tmp_path / "rec.csv"
    tab.export(str(path))
    rows = list(csv.reader(path.open()))
    assert rows[0] == ["time_s", "motor.speed", "motor.current"]
    assert len(rows) == 1 + 3 * CHUNK and float(rows[-1][1]) == pytest.approx(float(rows[-1][0]) * RATE)


def test_session_round_trip(tab, qt_app):
    """get_config()/load_config() keep variables, settings and colors."""
    from pyx2cscope.gui.qt.tabs.stream_view_tab import StreamViewTab

    tab._sample_time.setValue(7)
    tab._color_combos[2].setCurrentIndex(3)
    config = tab.get_config()
    other = StreamViewTab(tab._app_state)
    other.load_config(config)
    assert other.get_config() == config


def test_auto_sample_factor_field(tab):
    """With 'auto' the factor field is greyed out and shows the factor the device uses while streaming."""
    tab._auto_sample_time.setChecked(False)
    assert tab._sample_time.isEnabled()
    tab._auto_sample_time.setChecked(True)
    assert not tab._sample_time.isEnabled()
    tab._sample_time.setValue(2)
    tab._on_start_clicked()
    tab.scope.stream.status.prescaler = RAISED_PRESCALER   # the device doubled the factor twice
    pump(tab, 1)
    factor = RAISED_PRESCALER + 1
    assert tab._sample_time.value() == factor and f"stream sample factor {factor}" in tab._status.text()
    tab._on_start_clicked()
    tab._auto_sample_time.setChecked(False)
    assert tab._sample_time.isEnabled()


def test_stream_does_not_touch_scope_channels(tab):
    """The stream variables go to start_stream(); the scope channel list is not changed."""
    tab.scope.channels = ["scope.var"]
    tab._on_start_clicked()
    assert tab.scope.channels == ["scope.var"]
    assert [v.info.name for v in tab.scope.started_with] == ["motor.speed", "motor.current"]


def test_main_window_has_stream_tab(qt_app):
    """The main window shows the Stream tab after Data Views and stores it in the session."""
    from pyx2cscope.gui.qt.main_window import MainWindow

    window = MainWindow()
    titles = [window._tab_widget.tabText(i) for i in range(window._tab_widget.count())]
    assert titles.index("Stream") == titles.index("Data Views") + 1
    assert "stream_view" in window._build_config()
    window.close()


def test_stream_tab_enabled_only_with_streaming_firmware(qt_app):
    """The Stream tab is disabled without connection and with firmware that cannot stream."""
    from pyx2cscope.gui.qt.main_window import MainWindow

    window = MainWindow()
    index = window._tab_widget.indexOf(window._stream_view_tab)
    assert not window._tab_widget.isTabEnabled(index)
    scope = MagicMock()
    window._app_state._x2cscope = scope
    scope.supports_streaming.return_value = False
    window._update_stream_tab(True)
    assert not window._tab_widget.isTabEnabled(index)
    assert "does not support" in window._tab_widget.tabToolTip(index)
    scope.supports_streaming.return_value = True
    window._update_stream_tab(True)
    assert window._tab_widget.isTabEnabled(index)
    window._tab_widget.setCurrentIndex(index)
    window._update_stream_tab(False)
    assert not window._tab_widget.isTabEnabled(index) and window._tab_widget.currentIndex() == 0
    window.close()
