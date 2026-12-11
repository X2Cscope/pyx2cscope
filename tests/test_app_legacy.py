"""Configuration files of earlier pyX2Cscope versions opened as sessions (pyx2cscope.app.legacy)."""

import json

import pytest

from pyx2cscope.app import legacy
from pyx2cscope.app.core import AppCore
from tests.utils.fake_x2cscope import FakeX2CScope

SCALING = 0.5
GAIN = 2.0
TRIGGER_LEVEL = 10.0
TRIGGER_DELAY = 20
SAMPLE_TIME = 4
SAMPLE_FREQ_KHZ = 40
BAUD = 230400
TCP_PORT = 12666
CAN_TX_ID = 0x7F1
CAN_BAUD = 500_000

# v0.7.x (Qt and web GUI): lists of dicts
CONFIG_V07 = {
    "watch_view": [
        {"variable": "speed", "type": "int", "sfr": False, "live": 1, "value": 3, "scaling": SCALING, "offset": 1,
         "unit": "rpm"},
        {"variable": "LATE", "sfr": True, "live": 0, "scaling": 1, "offset": 0},
    ],
    "scope_view": [
        {"variable": "speed", "trigger": 0, "enable": 1, "color": "#FF0000", "gain": GAIN, "offset": 0},
        {"variable": "gain", "trigger": 1, "enable": 0, "gain": "1.0", "offset": "0.0"},
    ],
    "sample_control": {"triggerAction": "off", "sampleTime": SAMPLE_TIME, "sampleFreq": SAMPLE_FREQ_KHZ},
    "trigger_control": {"trigger_mode": 1, "trigger_edge": 0, "trigger_level": TRIGGER_LEVEL,
                        "trigger_delay": TRIGGER_DELAY},
    "view_mode": "Both",
}

# v0.6 / v0.7.0 (Qt GUI): dicts of columns
CONFIG_V06 = {
    "elf_file": "fw.elf",
    "com_port": "COM7",
    "baud_rate": BAUD,
    "watch_view": {"variables": ["speed", "mode"], "values": ["1", "2"], "scaling": ["0.5", "1"],
                   "offsets": ["0", "3"], "scaled_values": ["", ""], "live": [True, False]},
    "scope_view": {"variables": ["speed", "", "gain"], "trigger": [False, False, True], "scale": ["2", "1", "1"],
                   "offset": ["0", "0", "1"], "show": [True, True, False], "trigger_variable": "gain",
                   "trigger_level": "10", "trigger_delay": "20", "trigger_edge": "Falling", "trigger_mode": "Enable",
                   "sample_time_factor": "4", "single_shot": False},
    "view_mode": "Both",
    "tab3_view": {},
}


def test_v07_lists_are_converted():
    """Watch and scope lists, trigger and sample control of v0.7.x."""
    session = legacy.convert(CONFIG_V07)
    watch = session["watch"]["items"]
    assert [(w["name"], w["sfr"], w["live"]) for w in watch] == [("speed", False, True), ("LATE", True, False)]
    assert watch[0]["scaling"] == SCALING and watch[0]["unit"] == "rpm"
    scope = session["scope"]
    assert [c["name"] for c in scope["channels"]] == ["speed", "gain"]
    assert scope["channels"][0]["gain"] == GAIN and scope["channels"][1]["visible"] is False
    assert scope["trigger"] == {"enabled": True, "channel": "gain", "level": TRIGGER_LEVEL, "edge": "falling",
                                "delay": TRIGGER_DELAY}
    assert scope["sample_time"] == SAMPLE_TIME
    assert session["settings"]["update_frequency_hz"] == SAMPLE_FREQ_KHZ * legacy.KHZ
    assert "connection" not in session


def test_v06_columns_and_uart_connection_are_converted():
    """Column format and com_port/baud_rate of v0.6 / v0.7.0."""
    session = legacy.convert(CONFIG_V06)
    assert session["connection"] == {"elf_file": "fw.elf", "interface": "serial", "port": "COM7", "baud_rate": BAUD}
    assert [(w["name"], w["scaling"], w["offset"], w["live"]) for w in session["watch"]["items"]] == [
        ("speed", SCALING, 0.0, True), ("mode", 1.0, 3.0, False)]
    scope = session["scope"]
    assert [c["name"] for c in scope["channels"]] == ["speed", "gain"]
    assert scope["trigger"]["channel"] == "gain" and scope["trigger"]["enabled"] is True
    assert scope["trigger"]["edge"] == "falling" and scope["sample_time"] == SAMPLE_TIME


def test_tcp_and_can_connections_of_v07():
    """The Qt connection dict: TCP/IP and CAN names are mapped to the app's names."""
    tcp = legacy.convert({"connection": {"interface": "TCP/IP", "host": "10.0.0.2", "tcp_port": TCP_PORT},
                          "watch_view": []})
    assert tcp["connection"] == {"interface": "tcp", "host": "10.0.0.2", "tcp_port": TCP_PORT}
    can = legacy.convert({"connection": {"interface": "CAN", "bus_type": "pcan_usb", "channel": 1,
                                         "baudrate": "500000", "mode": "standard", "tx_id": "7F1", "rx_id": "7F0"},
                          "watch_view": []})
    assert can["connection"]["can_id_tx"] == CAN_TX_ID and can["connection"]["can_baud_rate"] == CAN_BAUD


def test_default_sample_freq_is_not_taken_over():
    """v0.7.x Qt always wrote 20 kHz; that does not replace the app's setting."""
    data = dict(CONFIG_V07, sample_control={"sampleTime": 1, "sampleFreq": 20})
    assert "settings" not in legacy.convert(data)


def test_session_files_are_not_legacy():
    """A session of the app is not taken for an old configuration."""
    assert not legacy.is_legacy({"format": "pyx2cscope-session", "watch": {}})
    assert legacy.is_legacy(CONFIG_V07) and legacy.is_legacy(CONFIG_V06)


@pytest.fixture
def core(tmp_path):
    """A backend with a fake target."""
    core = AppCore(roots=[str(tmp_path)], config_folder=str(tmp_path / "config"),
                   scope_factory=lambda **kw: FakeX2CScope(**kw))
    yield core
    core.shutdown()


def test_opening_an_old_config_keeps_the_connection(core, tmp_path):
    """A v0.7.x web config (no variable file) fills watch and scope and keeps the connection."""
    elf = tmp_path / "fw.elf"
    elf.write_bytes(b"\x7fELF")
    core.connect({"elf_file": str(elf), "port": "COM9"})
    config = tmp_path / "pyx2cscope_config.json"
    config.write_text(json.dumps(CONFIG_V07))
    result = core.open_session(str(config))
    assert core.device.connected and result["missing"] == []
    assert [i.name for i in core.watch.items] == ["speed", "LATE"]
    assert [c.name for c in core.scope.config.channels] == ["speed", "gain"]
    assert core.session_path is None            # Save asks for a new file, the old one is not overwritten
    assert core.recent.entries()[0]["path"] == str(config)


def test_opening_an_old_config_with_elf_connects(core, tmp_path):
    """A v0.6 Qt config with its variable file sets the connection and can connect."""
    (tmp_path / "fw.elf").write_bytes(b"\x7fELF")
    config = tmp_path / "old.json"
    config.write_text(json.dumps(dict(CONFIG_V06, elf_file=str(tmp_path / "fw.elf"))))
    result = core.open_session(str(config), connect=True)
    assert result["error"] is None and core.device.connected
    assert core.device.x2cscope.kwargs == {"port": "COM7", "baud_rate": BAUD}


def test_unknown_variables_are_reported(core, tmp_path):
    """Variables of an old file that are not in the variable file are listed."""
    elf = tmp_path / "fw.elf"
    elf.write_bytes(b"\x7fELF")
    core.connect({"elf_file": str(elf), "port": "COM9"})
    config = tmp_path / "old.json"
    config.write_text(json.dumps({"watch_view": [{"variable": "speed"}, {"variable": "gone.var"}]}))
    assert core.open_session(str(config))["unknown"] == ["gone.var"]


def test_user_example_file():
    """The configuration file of a v0.7.x user (tests/data/legacy_config_v07.json)."""
    from pathlib import Path

    data = json.loads((Path(__file__).parent / "data" / "legacy_config_v07.json").read_text())
    session = legacy.convert(data)
    names = [w["name"] for w in session["watch"]["items"]]
    assert names[0] == "SpeedReference" and len(names) == 8  # noqa: PLR2004
    kp = next(w for w in session["watch"]["items"] if w["name"] == "pid_speed.Kp")
    assert (kp["scaling"], kp["offset"], kp["live"]) == (2.0, 100.0, False)  # noqa: PLR2004
    scope = session["scope"]
    assert [c["name"] for c in scope["channels"]] == ["motorSpeedRPM", "SpeedReference"]
    assert scope["trigger"] == {"enabled": True, "channel": "SpeedReference", "level": 600.0, "edge": "rising",
                                "delay": 50}
    assert scope["sample_time"] == 30  # noqa: PLR2004
    assert "settings" not in session        # sampleFreq 20 kHz is the Qt default, not taken over


def test_upgrade_rewrites_the_old_file_in_place(core, tmp_path):
    """An old configuration file is rewritten in the new format under the same name; Save then writes there."""
    import json as json_module

    old = tmp_path / "pyX2Cscope_config.json"
    old.write_text(json_module.dumps({"watch_view": {"variables": ["speed"]}}))
    core.files.share_folder_of(str(old))
    assert core.open_session(str(old))["legacy"]
    assert core.upgrade_session(str(old)) == str(old)
    data = json_module.loads(old.read_text())
    assert data["format"] == "pyx2cscope-session" and core.session_path == str(old)
    with pytest.raises(ValueError, match="already in the new format"):
        core.upgrade_session(str(old))
    assert not core.open_session(str(old))["legacy"]
