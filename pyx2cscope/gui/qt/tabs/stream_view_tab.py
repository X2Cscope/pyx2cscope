"""Stream View tab: continuous scope streaming with a detail plot and an overview of the recording.

Top: the selected time window (follows the newest samples while "Follow" is on).
Bottom: the whole recording, coarse, with a region that selects the window shown on top. Dragging the
region, or zooming/panning the top plot with the mouse, turns "Follow" off; the recording continues.
The stream variables are independent of the Scope View channels; both can run at the same time.
Needs firmware with scope streaming (X2Cscope_EnableStreaming()).
"""

import csv
import logging
import time
from typing import TYPE_CHECKING, List, Optional

import numpy as np
import pyqtgraph as pg
from PyQt5 import QtCore
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QIcon, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
)

from pyx2cscope.gui.qt.dialogs.variable_selection import VariableSelectionDialog
from pyx2cscope.gui.qt.tabs.base_tab import BaseTab
from pyx2cscope.gui.stream_recorder import StreamRecorder

if TYPE_CHECKING:
    from pyx2cscope.gui.qt.models.app_state import AppState

REFRESH_MS = 40                 # plot refresh (25 frames per second)
OVERVIEW_EVERY = 5              # overview redraw every 5th refresh
RATE_WINDOW_S = 1.0             # samples/s is measured over this time
KEEP_ALIVE_S = 2.0
DEFAULT_WINDOW_S = 1.0
DEFAULT_MAX_MINUTES = 10
DEFAULT_UPDATE_HZ = 20000
WHEEL_ZOOM = 1.25
GAP_COLOR = (220, 0, 0)
DETAIL_STRETCH, OVERVIEW_STRETCH = 3, 1

COLORS = {
    "Blue": (0, 0, 255), "Red": (255, 0, 0), "Green": (0, 160, 0), "Magenta": (200, 0, 200),
    "Orange": (255, 140, 0), "Cyan": (0, 170, 200), "Purple": (128, 0, 128), "Black": (0, 0, 0),
}


class StreamViewTab(BaseTab):
    """Stream View: live stream of up to 8 scope channels, recording with overview and history."""

    MAX_CHANNELS = 8

    def __init__(self, app_state: "AppState", parent=None):
        """Create the tab.

        Args:
            app_state: The centralized application state.
            parent: Optional parent widget.
        """
        super().__init__(app_state, parent)
        self._variable_list: List[str] = []
        self._sfr: List[bool] = [False] * self.MAX_CHANNELS
        self._recorder: Optional[StreamRecorder] = None
        self._names: List[str] = []           # channels of the running/last recording
        self._rows: List[int] = []            # channel table rows of self._names
        self._streaming = False
        self._stream = None
        self._follow = True
        self._updating_range = False          # True while the tab itself moves region/view
        self._refresh_count = 0
        self._rate_marks: List[tuple] = []    # (wall time, samples) for samples/s
        self._curves = {}
        self._ov_curves = {}
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._setup_ui()
        self.on_connection_changed(False)

    # ------------------------------------------------------------------ UI

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        splitter = QSplitter(Qt.Vertical)
        self._detail = pg.PlotWidget()
        self._detail.setBackground("w")
        self._detail.showGrid(x=True, y=True)
        self._detail.setLabel("bottom", "time", units="s")
        self._detail.setMouseEnabled(x=True, y=False)      # wheel/drag move the time window
        self._detail.enableAutoRange(axis=pg.ViewBox.YAxis)
        self._detail.getViewBox().setAutoVisible(y=True)
        self._detail.getViewBox().disableAutoRange(axis=pg.ViewBox.XAxis)   # x follows the region only
        self._detail.addLegend(offset=(10, 10))
        self._detail.getViewBox().sigXRangeChanged.connect(self._on_detail_range_changed)
        splitter.addWidget(self._detail)

        self._overview = pg.PlotWidget()
        self._overview.setBackground("w")
        self._overview.setMouseEnabled(x=False, y=False)
        self._overview.hideAxis("left")
        self._overview.setMenuEnabled(False)
        self._region = pg.LinearRegionItem(values=(0, DEFAULT_WINDOW_S), brush=pg.mkBrush(0, 120, 215, 50))
        self._region.setZValue(10)
        self._region.sigRegionChanged.connect(self._on_region_changed)
        self._overview.addItem(self._region)
        self._gap_marks = pg.ScatterPlotItem(size=7, symbol="t", brush=pg.mkBrush(*GAP_COLOR), pen=None)
        self._overview.addItem(self._gap_marks)
        splitter.addWidget(self._overview)
        splitter.setStretchFactor(0, DETAIL_STRETCH)
        splitter.setStretchFactor(1, OVERVIEW_STRETCH)
        layout.addWidget(splitter, stretch=3)

        layout.addLayout(self._create_controls())
        self._status = QLabel("")
        self._status.setStyleSheet("color: #444;")
        layout.addWidget(self._status)
        layout.addWidget(self._create_channel_group())

    def _create_controls(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self._start_button = QPushButton("Start")
        self._start_button.setFixedSize(90, 28)
        self._start_button.clicked.connect(self._on_start_clicked)
        row.addWidget(self._start_button)

        row.addWidget(QLabel("Stream sample factor:"))
        self._sample_time = QSpinBox()
        self._sample_time.setRange(1, 65536)
        self._sample_time.setValue(10)
        self._sample_time.setToolTip("Stream every n-th X2Cscope_Update() call (independent of the scope)")
        row.addWidget(self._sample_time)
        self._auto_sample_time = QCheckBox("auto")
        self._auto_sample_time.setChecked(True)
        self._auto_sample_time.setToolTip("The device doubles the stream sample factor while samples are lost.\n"
                                          "While streaming, the field shows the factor in use.")
        self._auto_sample_time.toggled.connect(self._update_sample_factor_field)
        row.addWidget(self._auto_sample_time)

        row.addWidget(QLabel("Update rate (Hz):"))
        self._update_hz = QSpinBox()
        self._update_hz.setRange(1, 10_000_000)
        self._update_hz.setValue(DEFAULT_UPDATE_HZ)
        self._update_hz.setToolTip("Call rate of X2Cscope_Update() in the firmware (time axis and keep-alive)")
        row.addWidget(self._update_hz)

        row.addSpacing(15)
        row.addWidget(QLabel("Window (s):"))
        self._window_s = QDoubleSpinBox()
        self._window_s.setDecimals(3)
        self._window_s.setRange(0.001, 36000)
        self._window_s.setValue(DEFAULT_WINDOW_S)
        self._window_s.valueChanged.connect(self._on_window_changed)
        row.addWidget(self._window_s)
        self._follow_box = QCheckBox("Follow")
        self._follow_box.setChecked(True)
        self._follow_box.toggled.connect(self._on_follow_toggled)
        row.addWidget(self._follow_box)

        row.addSpacing(15)
        row.addWidget(QLabel("Keep (min):"))
        self._max_minutes = QSpinBox()
        self._max_minutes.setRange(1, 1440)
        self._max_minutes.setValue(DEFAULT_MAX_MINUTES)
        self._max_minutes.setToolTip("Older samples are dropped from the recording")
        self._max_minutes.valueChanged.connect(self._on_max_minutes_changed)
        row.addWidget(self._max_minutes)

        row.addStretch()
        self._clear_button = QPushButton("Clear")
        self._clear_button.clicked.connect(self._on_clear_clicked)
        row.addWidget(self._clear_button)
        self._export_button = QPushButton("Export...")
        self._export_button.clicked.connect(self._on_export_clicked)
        row.addWidget(self._export_button)
        return row

    def _create_channel_group(self) -> QGroupBox:
        group = QGroupBox("Stream Channels")
        grid = QGridLayout(group)
        for col, text in enumerate(["Variable", "Gain", "Offset", "Color", "Visible"]):
            grid.addWidget(QLabel(text), 0, col)
        self._var_edits: List[QLineEdit] = []
        self._gain_edits: List[QLineEdit] = []
        self._offset_edits: List[QLineEdit] = []
        self._color_combos: List[QComboBox] = []
        self._visible_boxes: List[QCheckBox] = []
        half = self.MAX_CHANNELS // 2
        for i in range(self.MAX_CHANNELS):
            row, col0 = (i % half) + 1, 0 if i < half else 6
            if i == half:
                for col, text in enumerate(["Variable", "Gain", "Offset", "Color", "Visible"]):
                    grid.addWidget(QLabel(text), 0, col0 + col)
            edit = QLineEdit()
            edit.setReadOnly(True)
            edit.setPlaceholderText("Search Variable")
            edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            edit.installEventFilter(self)
            self._var_edits.append(edit)
            grid.addWidget(edit, row, col0)
            gain = QLineEdit("1")
            gain.setFixedWidth(50)
            gain.setValidator(self.decimal_validator)
            gain.editingFinished.connect(self._redraw)
            self._gain_edits.append(gain)
            grid.addWidget(gain, row, col0 + 1)
            offset = QLineEdit("0")
            offset.setFixedWidth(50)
            offset.setValidator(self.decimal_validator)
            offset.editingFinished.connect(self._redraw)
            self._offset_edits.append(offset)
            grid.addWidget(offset, row, col0 + 2)
            combo = QComboBox()
            for name, rgb in COLORS.items():
                pixmap = QPixmap(16, 16)
                pixmap.fill(QColor(*rgb))
                combo.addItem(QIcon(pixmap), "", name)
            combo.setCurrentIndex(i % len(COLORS))
            combo.setFixedWidth(50)
            combo.currentIndexChanged.connect(lambda _i: self._apply_pens())
            self._color_combos.append(combo)
            grid.addWidget(combo, row, col0 + 3)
            visible = QCheckBox()
            visible.setChecked(True)
            visible.stateChanged.connect(lambda _s: self._apply_pens())
            self._visible_boxes.append(visible)
            grid.addWidget(visible, row, col0 + 4)
        grid.setColumnMinimumWidth(5, 20)
        return group

    # ------------------------------------------------------------------ app hooks

    def on_connection_changed(self, connected: bool):
        """Enable the tab when connected to firmware with streaming."""
        if not connected and self._streaming:
            self._end_stream("connection closed")
        x2cscope = self._app_state.x2cscope if connected else None
        supported = bool(x2cscope and x2cscope.supports_streaming())
        self._start_button.setEnabled(supported)
        for edit in self._var_edits:
            edit.setEnabled(connected)
        if not connected:
            self._set_status("Not connected.")
        elif not supported:
            self._set_status("The firmware does not support scope streaming (needs X2Cscope_EnableStreaming()).")
        elif not self._streaming:
            self._set_status("Select variables and press Start.")

    def on_variable_list_updated(self, variables: list):
        """Keep the variable list for the selection dialog."""
        self._variable_list = variables

    def eventFilter(self, source, event):  # noqa: N802
        """Open the variable selection dialog when a variable field is clicked."""
        if event.type() == QtCore.QEvent.MouseButtonPress and source in self._var_edits:
            self._select_variable(self._var_edits.index(source))
            return True
        return super().eventFilter(source, event)

    def _select_variable(self, index: int):
        if not self._variable_list or self._streaming:
            return
        dialog = VariableSelectionDialog(self._variable_list, self, sfr_variables=self._app_state.get_sfr_list(),
                                         show_clear=bool(self._var_edits[index].text()))
        if dialog.exec_() == QDialog.Accepted and dialog.selected_variable:
            if dialog.selected_variable == "[ Clear ]":
                self._var_edits[index].setText("")
                self._sfr[index] = False
            else:
                self._var_edits[index].setText(dialog.selected_variable)
                self._sfr[index] = dialog.sfr_selected

    # ------------------------------------------------------------------ start / stop

    def _on_start_clicked(self):
        if self._streaming:
            self._stop_stream()
        else:
            self._start_stream()

    def _start_stream(self):
        x2cscope = self._app_state.x2cscope
        if not x2cscope:
            return
        rows = [i for i, e in enumerate(self._var_edits) if e.text()]
        variables = []
        for i in rows:
            variable = x2cscope.get_variable(self._var_edits[i].text(), sfr=self._sfr[i])
            if variable is None:
                QMessageBox.warning(self, "Stream", f"Variable '{self._var_edits[i].text()}' not found.")
                return
            variables.append(variable)
        if not variables:
            QMessageBox.information(self, "Stream", "Select at least one variable.")
            return
        try:
            self._stream = x2cscope.start_stream(
                variables,
                stream_sample_time=self._sample_time.value(),
                update_frequency_hz=self._update_hz.value(),
                auto_stream_sample_time=self._auto_sample_time.isChecked(),
                keep_alive_s=KEEP_ALIVE_S,
            )
        except Exception as error:  # noqa: BLE001 - shown to the user
            logging.error("start stream: %s", error)
            QMessageBox.warning(self, "Stream", f"Could not start the stream:\n{error}")
            return
        self._rows = rows
        self._names = [v.info.name for v in variables]
        self._recorder = StreamRecorder(self._names, self._max_minutes.value() * 60.0)
        self._create_curves()
        self._streaming = True
        self._rate_marks = []
        self._start_button.setText("Stop")
        self._set_follow(True)
        self._update_sample_factor_field()
        self._timer.start(REFRESH_MS)

    def _stop_stream(self):
        x2cscope = self._app_state.x2cscope
        if x2cscope:
            try:
                x2cscope.stop_stream()
            except Exception as error:  # noqa: BLE001
                logging.warning("stop stream: %s", error)
        self._refresh()                 # the last samples
        self._end_stream(None)

    def _end_stream(self, reason: Optional[str]):
        self._timer.stop()
        self._streaming = False
        self._start_button.setText("Start")
        self._update_sample_factor_field()
        self._redraw()
        if reason:
            self._set_status(f"Stream ended: {reason}. " + self._recording_text())

    # ------------------------------------------------------------------ data

    def _create_curves(self):
        self._detail.clear()
        self._overview.clear()
        self._overview.addItem(self._region)
        self._overview.addItem(self._gap_marks)
        self._detail.addLegend(offset=(10, 10))
        self._curves, self._ov_curves = {}, {}
        for name in self._names:
            self._curves[name] = self._detail.plot([], [], name=name)
            self._ov_curves[name] = self._overview.plot([], [])
        self._detail_gaps = pg.ScatterPlotItem(size=8, symbol="t", brush=pg.mkBrush(*GAP_COLOR), pen=None)
        self._detail.addItem(self._detail_gaps)
        self._apply_pens()

    def _apply_pens(self):
        for row, name in zip(self._rows, self._names):
            rgb = COLORS.get(self._color_combos[row].currentData(), (0, 0, 255))
            visible = self._visible_boxes[row].isChecked()
            for curve, width in ((self._curves.get(name), 1.5), (self._ov_curves.get(name), 1)):
                if curve is not None:
                    curve.setPen(pg.mkPen(color=rgb, width=width))
                    curve.setVisible(visible)

    def _refresh(self):
        x2cscope = self._app_state.x2cscope
        if not x2cscope or self._recorder is None:
            return
        data = x2cscope.get_stream_data()
        if len(data):
            self._recorder.append(data.time, data.channels, data.gaps)
        elif data.lost:   # gap reported by a frame without samples
            self._recorder.total_lost += data.lost
        self._rate_marks.append((time.monotonic(), len(self._recorder) + self._recorder.dropped))
        while len(self._rate_marks) > 2 and self._rate_marks[-1][0] - self._rate_marks[0][0] > RATE_WINDOW_S:  # noqa: PLR2004
            self._rate_marks.pop(0)
        self._refresh_count += 1
        if self._follow:
            self._move_window_to_end()
        self._draw_detail()
        if self._refresh_count % OVERVIEW_EVERY == 0 or data.stopped:
            self._draw_overview()
        self._set_status(self._recording_text())
        self._update_sample_factor_field()
        error = getattr(self._stream, "error", None)
        if data.stopped:
            self._end_stream(data.stop_reason)
        elif error is not None:
            self._end_stream(f"communication error ({error})")

    def _recording_text(self) -> str:
        r = self._recorder
        if r is None:
            return ""
        rate = 0.0
        if len(self._rate_marks) > 1:
            (t0, n0), (t1, n1) = self._rate_marks[0], self._rate_marks[-1]
            rate = (n1 - n0) / (t1 - t0) if t1 > t0 else 0.0
        status = getattr(self._stream, "status", None)
        sample_time = (status.prescaler + 1) if status else self._sample_time.value()
        text = (f"Recording {r.t_end - r.t_start:.1f} s, {len(r)} samples"
                f"{f' ({r.dropped} older dropped)' if r.dropped else ''} | {rate:.0f} samples/s | "
                f"lost {r.total_lost} | stream sample factor {sample_time}")
        return text

    def _scaled(self, row: int, values: np.ndarray) -> np.ndarray:
        gain = self.safe_float(self._gain_edits[row].text(), 1.0)
        offset = self.safe_float(self._offset_edits[row].text(), 0.0)
        return values * gain + offset if (gain != 1.0 or offset != 0.0) else values

    def _draw_detail(self):
        r = self._recorder
        if r is None or not len(r):
            return
        t0, t1 = self._region.getRegion()
        width = max(200, self._detail.width())
        plot = r.window(t0, t1, max_points=2 * width)
        for row, name in zip(self._rows, self._names):
            self._curves[name].setData(plot.x, self._scaled(row, plot.y[name]), connect=plot.connect)
        self._detail_gaps.setData(plot.gaps, np.full(len(plot.gaps), self._gap_y(plot)))
        self._set_detail_range(t0, t1)

    def _gap_y(self, plot) -> float:
        values = [self._scaled(row, plot.y[n]) for row, n in zip(self._rows, self._names) if len(plot.y[n])]
        return float(min(np.nanmin(v) for v in values)) if values else 0.0

    def _draw_overview(self):
        r = self._recorder
        if r is None or not len(r):
            return
        plot = r.overview()
        for row, name in zip(self._rows, self._names):
            self._ov_curves[name].setData(plot.x, self._scaled(row, plot.y[name]), connect=plot.connect)
        self._gap_marks.setData(plot.gaps, np.full(len(plot.gaps), self._gap_y(plot)))
        self._updating_range = True
        self._overview.setXRange(r.t_start, max(r.t_end, r.t_start + self._window_s.value()), padding=0.01)
        self._updating_range = False

    def _redraw(self):
        self._draw_detail()
        self._draw_overview()

    # ------------------------------------------------------------------ window, follow, region

    def _set_follow(self, follow: bool):
        self._follow = follow
        self._follow_box.blockSignals(True)
        self._follow_box.setChecked(follow)
        self._follow_box.blockSignals(False)

    def _on_follow_toggled(self, checked: bool):
        self._follow = checked
        if checked:
            self._move_window_to_end()
            self._draw_detail()

    def _move_window_to_end(self):
        r = self._recorder
        end = r.t_end if r and len(r) else self._window_s.value()
        self._set_region(max(end - self._window_s.value(), r.t_start if r and len(r) else 0.0), end)

    def _set_region(self, t0: float, t1: float):
        self._updating_range = True
        self._region.setRegion((t0, t1))
        self._updating_range = False

    def _set_detail_range(self, t0: float, t1: float):
        self._updating_range = True
        self._detail.setXRange(t0, t1, padding=0)
        self._updating_range = False

    def _on_window_changed(self, width: float):
        if self._updating_range:
            return
        t0, t1 = self._region.getRegion()
        if self._follow:
            self._move_window_to_end()
        else:
            center = (t0 + t1) / 2
            self._set_region(center - width / 2, center + width / 2)
        self._draw_detail()

    def _on_region_changed(self):
        """The user dragged the region in the overview: show that window, stop following."""
        if self._updating_range:
            return
        self._set_follow(False)
        t0, t1 = self._region.getRegion()
        self._sync_window_width(t1 - t0)
        self._draw_detail()

    def _on_detail_range_changed(self, _viewbox, x_range):
        """The user zoomed or panned the detail plot: move the region accordingly."""
        if self._updating_range:
            return
        self._set_follow(False)
        t0, t1 = x_range
        self._set_region(t0, t1)
        self._sync_window_width(t1 - t0)
        self._draw_detail()

    def _sync_window_width(self, width: float):
        self._updating_range = True
        self._window_s.setValue(max(self._window_s.minimum(), width))
        self._updating_range = False

    def _on_max_minutes_changed(self, minutes: int):
        if self._recorder is not None:
            self._recorder.max_duration_s = minutes * 60.0

    # ------------------------------------------------------------------ clear / export

    def _on_clear_clicked(self):
        if self._recorder is not None:
            self._recorder.clear()
            self._rate_marks = []
            for curve in list(self._curves.values()) + list(self._ov_curves.values()):
                curve.setData([], [])
            self._gap_marks.setData([], [])
            self._set_region(0, self._window_s.value())
            self._set_status(self._recording_text())

    def _on_export_clicked(self):
        r = self._recorder
        if r is None or not len(r):
            QMessageBox.information(self, "Export", "The recording is empty.")
            return
        path, _filter = QFileDialog.getSaveFileName(self, "Export recording", "stream.csv",
                                                     "CSV (*.csv);;NumPy (*.npz)")
        if not path:
            return
        self.export(path)

    def export(self, path: str):
        """Write the recording (raw values, without gain/offset) to CSV or, for *.npz, NumPy."""
        t, values = self._recorder.arrays()
        if path.lower().endswith(".npz"):
            np.savez_compressed(path, time_s=t, **{f"ch{i}": values[n] for i, n in enumerate(self._names)},
                                names=np.array(self._names))
            return
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["time_s", *self._names])
            columns = [values[n] for n in self._names]
            for i in range(len(t)):
                writer.writerow([f"{t[i]:.9g}", *(f"{c[i]:.9g}" for c in columns)])

    # ------------------------------------------------------------------ session

    def get_config(self) -> dict:
        """Return the tab settings for the session file."""
        return {
            "variables": [e.text() for e in self._var_edits],
            "sfr": list(self._sfr),
            "gain": [e.text() for e in self._gain_edits],
            "offset": [e.text() for e in self._offset_edits],
            "color": [c.currentData() for c in self._color_combos],
            "show": [b.isChecked() for b in self._visible_boxes],
            "stream_sample_time": self._sample_time.value(),
            "auto_stream_sample_time": self._auto_sample_time.isChecked(),
            "update_frequency_hz": self._update_hz.value(),
            "window_s": self._window_s.value(),
            "keep_minutes": self._max_minutes.value(),
        }

    def load_config(self, config: dict):
        """Apply settings from a session file (missing keys keep their current value)."""
        def column(key, default):
            values = list(config.get(key, []))
            return values + [default] * (self.MAX_CHANNELS - len(values))

        for i, (name, sfr, gain, offset, color, show) in enumerate(zip(
                column("variables", ""), column("sfr", False), column("gain", "1"), column("offset", "0"),
                column("color", None), column("show", True))):
            if i >= self.MAX_CHANNELS:
                break
            self._var_edits[i].setText(name or "")
            self._sfr[i] = bool(sfr)
            self._gain_edits[i].setText(str(gain))
            self._offset_edits[i].setText(str(offset))
            index = self._color_combos[i].findData(color) if color else -1
            if index >= 0:
                self._color_combos[i].setCurrentIndex(index)
            self._visible_boxes[i].setChecked(bool(show))
        for key, widget in (("stream_sample_time", self._sample_time), ("update_frequency_hz", self._update_hz),
                            ("keep_minutes", self._max_minutes)):
            if key in config:
                widget.setValue(int(config[key]))
        if "window_s" in config:
            self._window_s.setValue(float(config["window_s"]))
        if "auto_stream_sample_time" in config:
            self._auto_sample_time.setChecked(bool(config["auto_stream_sample_time"]))

    # ------------------------------------------------------------------ helpers

    def _update_sample_factor_field(self, *_args):
        """Grey out the sample factor with 'auto' and show the factor the device uses while streaming.

        Without 'auto' the field can be edited; the value is applied at the next start.
        """
        auto = self._auto_sample_time.isChecked()
        self._sample_time.setEnabled(not auto)
        status = getattr(self._stream, "status", None) if self._streaming else None
        if auto and status is not None:
            self._sample_time.blockSignals(True)
            self._sample_time.setValue(status.prescaler + 1)
            self._sample_time.blockSignals(False)

    def _set_status(self, text: str):
        self._status.setText(text)

    @property
    def is_streaming(self) -> bool:
        """True while the stream runs."""
        return self._streaming

    def shutdown(self):
        """Stop the stream when the window closes."""
        if self._streaming:
            self._stop_stream()

