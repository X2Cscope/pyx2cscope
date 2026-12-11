"""Tests of the demo (pyx2cscope --demo): the simulated motor target and the demo dashboard."""

import json
import os

import pytest

from pyx2cscope.app import demo
from pyx2cscope.app.core import AppCore
from pyx2cscope.app.dashboard import MULTI_KINDS, STATIC_KINDS, WIDGET_KINDS, DashboardService
from pyx2cscope.app.device import Device, describe
from pyx2cscope.app.events import EventBus
from pyx2cscope.app.launcher import _start_demo
from pyx2cscope.app.scope import ScopeConfig
from pyx2cscope.x2cscope import TriggerConfig

CLOCK_START_S = 12345.6
GRID_COLUMNS = 12
REFERENCE_RPM = 1500
SETTLED_S = 5.0
SPEED_TOLERANCE_RPM = 200
HIGH_LOAD = 1.5
OVERHEAT_S = 120.0
TRIGGER_DELAY = 50
CAPTURES = 20
NEVER_LEVEL_MA = 30000
STREAM_S = 0.5
STREAM_FREQUENCY_HZ = 20_000.0
DASHBOARD_FILE = os.path.join(demo.RESOURCES, demo.DEMO_DASHBOARD)


class Clock:
    """A clock the test moves forward."""

    def __init__(self):
        """Start at an arbitrary time, like time.monotonic()."""
        self.now = CLOCK_START_S

    def __call__(self):
        """Return the time."""
        return self.now


@pytest.fixture
def clock():
    """The time of the simulation."""
    return Clock()


@pytest.fixture
def target(clock):
    """A demo target on the test clock."""
    return demo.DemoTarget(clock=clock, seed=1)


def run(target, clock, seconds):
    """Let the simulation run."""
    clock.now += seconds
    target.read("app.counter")


def load_dashboard():
    """Return the demo dashboard file."""
    with open(DASHBOARD_FILE, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------- simulated motor


def test_motor_follows_the_reference(target, clock):
    """Enable starts the motor; the speed reaches the reference (minus the load droop), disable stops it."""
    assert target.read("motor.state") == demo.STOPPED
    target.get_variable("motor.speedReference").set_value(REFERENCE_RPM)
    target.get_variable("motor.enable").set_value(1)
    run(target, clock, 0.1)
    assert target.read("motor.state") == demo.STARTING
    run(target, clock, SETTLED_S)
    assert target.read("motor.state") == demo.RUNNING
    assert abs(target.read("motor.speedMeasured") - REFERENCE_RPM) < SPEED_TOLERANCE_RPM
    assert target.read("motor.iq") > 0 and len(target.read("motor.iabc")) == 3  # noqa: PLR2004
    target.get_variable("motor.enable").set_value(0)
    run(target, clock, 4 * SETTLED_S)
    assert target.read("motor.state") == demo.STOPPED
    assert target.read("motor.speedMeasured") == 0


def test_overtemperature_trips_and_clearing_restarts(target, clock):
    """A high load heats the motor until the fault stops it; clearing the flags ends the fault."""
    target.get_variable("motor.enable").set_value(1)
    target.get_variable("motor.loadTorque").set_value(HIGH_LOAD)
    run(target, clock, OVERHEAT_S)
    assert target.read("motor.faultFlags") & demo.FAULT_OVERTEMPERATURE
    assert target.read("motor.state") == demo.FAULT and target.read("motor.enable") == 0
    target.get_variable("motor.faultFlags").set_value(0)
    run(target, clock, 0.1)
    assert target.read("motor.state") == demo.STOPPED


def test_heartbeat_and_user_led(target, clock):
    """Bit 3 of LATE blinks while the motor runs, bit 5 follows app.userLed."""
    target.get_variable("motor.enable").set_value(1)
    target.get_variable("app.userLed").set_value(1)
    seen = set()
    for _ in range(8):
        run(target, clock, 0.13)
        late = target.get_variable("LATE", sfr=True).get_value()
        seen.add(bool(late & (1 << demo.HEARTBEAT_BIT)))
        assert late & (1 << demo.USER_LED_BIT)
    assert seen == {True, False}


def test_variables_describe_like_the_widgets_expect(target):
    """Every type of value widget has a variable: enum, bool, bits, array, int and float."""
    kinds = {name: describe(target.get_variable(name)).kind for name in
             ("motor.state", "motor.enable", "motor.faultFlags", "motor.iabc", "motor.speedReference", "motor.kp")}
    assert kinds == {"motor.state": "enum", "motor.enable": "bool", "motor.faultFlags": "bits",
                     "motor.iabc": "array", "motor.speedReference": "int", "motor.kp": "float"}
    assert target.get_variable("nope") is None and target.get_variable("motor.kp", sfr=True) is None
    with pytest.raises(ValueError):
        target.get_variable("motor.speedReference").set_value(40000)


def test_triggered_capture(target, clock):
    """The capture is ready when the buffer is full; the trigger event comes after the pre-trigger samples."""
    target.get_variable("motor.enable").set_value(1)
    run(target, clock, SETTLED_S)
    target.clear_all_scope_channel()
    target.add_scope_channel(target.get_variable("motor.iabc[0]"))
    target.add_scope_channel(target.get_variable("motor.speedMeasured"))
    target.set_sample_time(2)
    target.set_scope_trigger(TriggerConfig(target.get_variable("motor.iabc[0]"), trigger_level=0,
                                           trigger_delay=TRIGGER_DELAY, trigger_edge=1))
    for _ in range(CAPTURES):          # the currents are noisy: the edge must be where the trigger saw it
        target.request_scope_data()
        assert not target.is_scope_data_ready()
        clock.now += 1.0
        assert target.is_scope_data_ready()
        data = target.get_scope_channel_data()
        phase_a = data["motor.iabc[0]"]
        assert len(phase_a) == len(data["motor.speedMeasured"]) == demo.SCOPE_BUFFER_BYTES // 4
        assert phase_a[TRIGGER_DELAY - 1] < 0 <= phase_a[TRIGGER_DELAY]


def test_trigger_that_never_fires(target, clock):
    """Like a real target, a capture whose trigger does not fire never gets ready."""
    target.add_scope_channel(target.get_variable("motor.iabc[0]"))
    target.set_scope_trigger(TriggerConfig(target.get_variable("motor.iabc[0]"), trigger_level=NEVER_LEVEL_MA,
                                           trigger_edge=1))
    target.request_scope_data()
    clock.now += 10.0
    assert not target.is_scope_data_ready()


def test_stream(target, clock):
    """The stream delivers samples at the rate the simulated link allows, until stopped."""
    target.get_variable("motor.enable").set_value(1)
    run(target, clock, 1.0)
    target.start_stream([target.get_variable("motor.ialpha"), target.get_variable("motor.speedMeasured")],
                        update_frequency_hz=STREAM_FREQUENCY_HZ)
    with pytest.raises(RuntimeError):
        target.request_scope_data()
    clock.now += STREAM_S
    data = target.get_stream_data()
    assert len(data) == int(STREAM_S * demo.MAX_STREAM_RATE_HZ)
    assert data.ticks[1] - data.ticks[0] == STREAM_FREQUENCY_HZ / demo.MAX_STREAM_RATE_HZ
    assert set(data.channels) == {"motor.ialpha", "motor.speedMeasured"}
    target.stop_stream()
    assert not target.is_streaming() and len(target.get_stream_data()) == 0


# ---------------------------------------------------------------------- demo dashboard


def test_dashboard_uses_every_widget_type():
    """The demo dashboard shows every widget type, with unique ids, inside the 12 grid columns."""
    data = load_dashboard()
    widgets = data["widgets"]
    assert data["format"] == "pyx2cscope-dashboard" and data["layout"] == "grid"
    assert {w["kind"] for w in widgets} == set(WIDGET_KINDS)
    assert len({w["id"] for w in widgets}) == len(widgets)
    assert all(w["x"] + w["w"] <= GRID_COLUMNS for w in widgets)


def test_dashboard_loads_without_skipped_widgets(target):
    """Every widget of the file is valid (invalid ones would be dropped when loading)."""
    service = DashboardService(Device(EventBus(), lambda **kw: target))
    service.load(load_dashboard())
    assert len(service.widgets) == len(load_dashboard()["widgets"])


def test_dashboard_variables_exist(target):
    """Every variable of the widgets and the scope channels is a variable of the demo target."""
    data = load_dashboard()
    names = []
    for widget in data["widgets"]:
        if widget["kind"] in MULTI_KINDS:
            names += [(v["name"], v["sfr"]) for v in widget["vars"]]
        elif widget["kind"] not in STATIC_KINDS:
            names.append((widget["name"], widget["sfr"]))
    names += [(c["name"], c["sfr"]) for c in ScopeConfig.from_dict(data["scope"]).to_dict()["channels"]]
    assert [n for n, sfr in names if target.get_variable(n, sfr=sfr) is None] == []


def test_demo_script_compiles():
    """The script of the script button is valid Python."""
    path = os.path.join(demo.RESOURCES, demo.DEMO_SCRIPT)
    with open(path, encoding="utf-8") as f:
        compile(f.read(), path, "exec")


# ---------------------------------------------------------------------- install and start


def test_install_keeps_changed_files(tmp_path):
    """The demo files are copied once; a changed dashboard is not overwritten."""
    dashboard = demo.install_demo(str(tmp_path))
    assert os.path.isfile(dashboard)
    folder = os.path.dirname(dashboard)
    assert sorted(os.listdir(folder)) == sorted([demo.DEMO_DASHBOARD, demo.DEMO_SCRIPT, demo.DEMO_VARIABLE_FILE])
    with open(dashboard, "w", encoding="utf-8") as f:
        f.write("changed")
    demo.install_demo(str(tmp_path))
    with open(dashboard, encoding="utf-8") as f:
        assert f.read() == "changed"


def test_start_demo_connects_and_opens_the_dashboard(tmp_path):
    """--demo: the simulated target is connected, the dashboard is open and its file paths point to the demo folder."""
    config = tmp_path / "config"
    core = AppCore(roots=[str(tmp_path)], config_folder=str(config), scope_factory=demo.DemoTarget, autosave=False)
    try:
        _start_demo(core)
        folder = config / demo.DEMO_DIR_NAME
        assert core.device.connected
        assert core.device.device_info["processor_id"].startswith("Simulated")
        assert core.dashboard.file_path == str(folder / demo.DEMO_DASHBOARD)
        props = {w.kind: w.props for w in core.dashboard.widgets}
        assert props["script"]["path"] == str(folder / demo.DEMO_SCRIPT)
        assert props["logger"]["file"] == str(folder / "demo_log.csv")
        assert not core.dashboard.status()["file_modified"]
        assert core.scope.config.trigger.enabled
        values = core.dashboard.read_once()
        assert values
        core.shutdown()
        assert not core.autosave()
        assert not os.path.exists(config / "app_last_session.json")
    finally:
        core.shutdown()
