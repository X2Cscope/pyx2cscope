"""Tests of the application backend (pyx2cscope.app) with a fake target, through the REST API and WebSocket."""

import json
import os
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from pyx2cscope.app.core import AppCore  # noqa: E402
from pyx2cscope.app.server import create_app  # noqa: E402
from pyx2cscope.app.streaming import decode_stream_message  # noqa: E402
from tests.utils.fake_x2cscope import FakeX2CScope  # noqa: E402

HTTP_OK = 200
HTTP_FORBIDDEN = 403
HTTP_NOT_FOUND = 404
HTTP_CONFLICT = 409
HTTP_UNPROCESSABLE = 422
WAIT_S = 5.0
SPEED = 100
NEW_SPEED = 250
CAPTURE_SAMPLES = 100
UPDATE_HZ = 1000.0
RAMP_RATE = 2000.0
SAMPLE_FACTOR = 2
TRIGGER_DELAY = 10
SCRIPT_EXIT = 3
ENUM_ON = 1


def wait_for(predicate, timeout=WAIT_S):
    """Wait until predicate() is true."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def elf_file(tmp_path):
    """A dummy variable file."""
    path = tmp_path / "firmware.elf"
    path.write_bytes(b"\x7fELF")
    return str(path)


@pytest.fixture
def core(tmp_path):
    """A backend with a fake target, files shared from tmp_path."""
    core = AppCore(desktop=False, roots=[str(tmp_path)], config_folder=str(tmp_path / "config"),
                   scope_factory=lambda **kw: FakeX2CScope(**kw))
    yield core
    core.shutdown()


@pytest.fixture
def client(core):
    """A test client of the API."""
    # a loopback-only server accepts only loopback host names (the default "testserver" is refused)
    # a client of this computer (no password needed)
    app = create_app(core, static_dir=core.files.roots[0] / "nostatic")
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 50000)) as client:
        yield client


@pytest.fixture
def connected(client, elf_file):
    """A client connected to the fake target."""
    r = client.post("/api/connect", json={"elf_file": elf_file, "interface": "serial", "port": "COM9"})
    assert r.status_code == HTTP_OK, r.text
    return client


def test_info_and_frontend_placeholder(client):
    """The API answers and / explains that the frontend is not built."""
    assert client.get("/api/info").json()["desktop"] is False
    assert "not built" in client.get("/").text
    assert client.get("/openapi.json").status_code == HTTP_OK


def test_connect_status_and_disconnect(connected, core):
    """Connecting passes the interface settings to X2CScope; disconnect closes it."""
    status = connected.get("/api/status").json()
    assert status["connected"] and status["variables"] == len(FakeX2CScope.instances[-1].list_variables())
    assert core.device.x2cscope.kwargs == {"port": "COM9", "baud_rate": 115200}
    assert connected.post("/api/disconnect").json()["connected"] is False
    assert not FakeX2CScope.instances[-1].connected


@pytest.fixture
def other_computer(monkeypatch):
    """Requests count as coming from another computer: only the shared folders may be used."""
    monkeypatch.setattr("pyx2cscope.app.files.request_is_local", lambda: False)


def test_connect_rejects_files_outside_the_roots(client, tmp_path, other_computer):
    """In remote mode only files in the shared folders can be used."""
    outside = os.path.join(os.path.dirname(str(tmp_path)), "other.elf")
    r = client.post("/api/connect", json={"elf_file": outside})
    assert r.status_code == HTTP_FORBIDDEN


def test_connect_tcp_and_can_parameters(client, core, elf_file):
    """TCP and CAN settings are mapped to the X2CScope keyword arguments."""
    client.post("/api/connect", json={"elf_file": elf_file, "interface": "tcp", "host": "10.0.0.2", "tcp_port": 1234})
    assert core.device.x2cscope.kwargs == {"host": "10.0.0.2", "tcp_port": 1234}
    client.post("/api/connect", json={"elf_file": elf_file, "interface": "can", "can_bustype": "socketcan",
                                      "can_channel": "can0"})
    assert core.device.x2cscope.kwargs["bustype"] == "socketcan"
    assert core.device.x2cscope.kwargs["channel"] == "can0"


def test_variables_search_describe_read_write(connected):
    """Search, description (kind), read and write with range check."""
    assert connected.get("/api/variables", params={"q": "buf"}).json() == {"names": ["buf", "buf[0]", "buf[1]"],
                                                                         "total": 3}
    assert connected.get("/api/variables", params={"sfr": True}).json()["names"] == ["LATE"]
    kinds = {n: connected.get("/api/variable", params={"name": n}).json()["kind"]
             for n in ("speed", "gain", "flag", "mode", "buf")}
    assert kinds == {"speed": "int", "gain": "float", "flag": "bool", "mode": "enum", "buf": "array"}
    assert connected.get("/api/variable", params={"name": "mode"}).json()["enum"]["ON"] == ENUM_ON
    assert connected.post("/api/read", json={"name": "speed"}).json()["value"] == SPEED
    assert connected.post("/api/write", json={"name": "speed", "value": NEW_SPEED}).json()["value"] == NEW_SPEED
    assert connected.post("/api/write", json={"name": "speed", "value": 1e6}).status_code == HTTP_UNPROCESSABLE
    assert connected.post("/api/write", json={"name": "speed", "value": 1.5}).status_code == HTTP_UNPROCESSABLE
    assert connected.post("/api/write", json={"name": "buf", "value": 1}).status_code == HTTP_UNPROCESSABLE
    assert connected.post("/api/read", json={"name": "nope"}).status_code == HTTP_NOT_FOUND


def test_not_connected_is_a_conflict(client):
    """Target actions without a connection give 409."""
    assert client.post("/api/read", json={"name": "speed"}).status_code == HTTP_CONFLICT
    assert client.post("/api/scope/start", json={}).status_code == HTTP_CONFLICT


def test_watch_list_and_events(connected):
    """Watch items are polled and published over the WebSocket, with scaling."""
    connected.post("/api/watch/items", json={"name": "speed", "scaling": 2.0, "offset": 1.0})
    connected.post("/api/watch/items", json={"name": "buf"})
    connected.patch("/api/watch/items", json={"name": "buf", "live": False})
    with connected.websocket_connect("ws://localhost/ws") as ws:
        topics = {}
        for _ in range(30):
            message = json.loads(ws.receive_text())
            topics.setdefault(message["topic"], message["data"])
            if "watch" in topics:
                break
    assert [i["name"] for i in topics["watch_list"]["items"]] == ["speed", "buf"]
    row = topics["watch"]["values"][0]
    assert row["raw"] == SPEED and row["value"] == SPEED * 2 + 1
    assert connected.post("/api/watch/read").json()["values"][1]["raw"] == [1, 2, 3, 4]
    connected.delete("/api/watch/items", params={"name": "speed"})
    assert [i["name"] for i in connected.get("/api/watch").json()["items"]] == ["buf"]


def test_write_refreshes_watch_rows_that_are_not_live(connected, core):
    """After a write, the watch shows the new value also when the row is not live (the poller skips it)."""
    for name in ("speed", "buf", "gain"):
        connected.post("/api/watch/items", json={"name": name})
        connected.patch("/api/watch/items", json={"name": name, "live": False})
    connected.post("/api/watch/read")
    core.watch.values.clear()
    published = []
    core.bus.subscribe(lambda topic, data: published.append(data) if topic == "watch" else None)
    connected.post("/api/write", json={"name": "speed", "value": NEW_SPEED})
    assert [(r["name"], r["raw"]) for p in published for r in p["values"]] == [("speed", NEW_SPEED)]
    connected.post("/api/write", json={"name": "buf[1]", "value": 7})
    assert set(core.watch.values) == {"0:speed", "0:buf"}      # the array of the element, not "gain"


def test_scope_single_capture(connected, core):
    """A single capture is configured on the target and published with its time axis."""
    connected.put("/api/settings", json={"update_frequency_hz": UPDATE_HZ})
    config = {"channels": [{"name": "speed"}, {"name": "gain", "gain": 2.0}], "sample_time": SAMPLE_FACTOR,
              "trigger": {"enabled": True, "channel": "speed", "level": 10, "edge": "falling",
                          "delay": TRIGGER_DELAY}}
    assert connected.put("/api/scope/config", json=config).status_code == HTTP_OK
    connected.post("/api/scope/start", json={"single": True})
    assert wait_for(lambda: core.scope.last is not None and core.scope.state == "idle")
    last = core.scope.last
    fake = core.device.x2cscope
    assert fake.scope_channels == ["speed", "gain"] and fake.sample_time == SAMPLE_FACTOR
    assert fake.trigger.trigger_edge == 0 and fake.trigger.trigger_delay == TRIGGER_DELAY
    assert last["samples"] == CAPTURE_SAMPLES and last["dt"] == pytest.approx(SAMPLE_FACTOR / UPDATE_HZ)
    assert last["t0"] == pytest.approx(-TRIGGER_DELAY * SAMPLE_FACTOR / UPDATE_HZ)
    assert last["channels"]["gain"][5] == 2 * last["channels"]["speed"][5]


def test_opening_a_session_replaces_everything(connected, core, tmp_path, elf_file):
    """Watch, scope and stream of the previous session are replaced; its capture and values are gone."""
    connected.post("/api/watch/items", json={"name": "speed"})
    connected.post("/api/watch/read")
    connected.put("/api/scope/config", json={"channels": [{"name": "speed"}]})
    connected.post("/api/scope/start", json={"single": False})
    assert wait_for(lambda: core.scope.last is not None)
    core.stream.channels, core.stream.sfr = ["speed"], [False]

    other = tmp_path / "other.x2cs.json"
    other.write_text(json.dumps({
        "format": "pyx2cscope-session", "version": 1, "name": "other",
        "connection": {"elf_file": elf_file, "interface": "serial", "port": "COM9"},
        "watch": {"items": [{"name": "gain"}]},
        "scope": {"channels": [{"name": "gain"}]},
        "stream": {"channels": []},
    }))
    result = connected.post("/api/session/open", json={"path": str(other), "connect": True}).json()
    assert result["error"] is None
    assert [i["name"] for i in connected.get("/api/watch").json()["items"]] == ["gain"]
    assert "speed" not in str(core.watch.values)
    assert [c.name for c in core.scope.config.channels] == ["gain"]
    assert core.scope.state == "idle" and core.scope.last is None
    assert core.stream.channels == [] and core.stream.recorder is None


def test_scope_continuous_and_stop(connected, core):
    """Continuous captures repeat until stopped."""
    connected.put("/api/scope/config", json={"channels": [{"name": "speed"}]})
    connected.post("/api/scope/start", json={"single": False})
    assert wait_for(lambda: core.scope.captures >= SCRIPT_EXIT)
    assert connected.post("/api/scope/stop").json()["state"] == "idle"
    count = core.scope.captures
    time.sleep(0.2)
    assert core.scope.captures == count


def test_scope_config_rejects_more_than_eight_channels(connected):
    """At most eight channels."""
    config = {"channels": [{"name": "speed"}] * 9}
    assert connected.put("/api/scope/config", json=config).status_code == HTTP_UNPROCESSABLE


def test_stream_binary_messages_and_export(connected, core, tmp_path):
    """The stream samples arrive as binary messages and can be exported."""
    with connected.websocket_connect("ws://localhost/ws") as ws:
        ws.send_text(json.dumps({"type": "subscribe", "topics": ["stream"]}))
        time.sleep(0.1)
        r = connected.post("/api/stream/start", json={"channels": [{"name": "speed"}, {"name": "gain"}]})
        assert r.status_code == HTTP_OK and r.json()["running"]
        message = None
        for _ in range(50):
            data = ws.receive()
            if data.get("bytes"):
                message = decode_stream_message(data["bytes"])
                break
    assert message and len(message["channels"]) == len(["speed", "gain"])
    assert len(message["time"]) == len(message["channels"][0]) > 0
    connected.post("/api/stream/stop")
    assert core.stream.samples > 0
    out = tmp_path / "rec.csv"
    assert connected.post("/api/stream/export", json={"path": str(out)}).json()["samples"] > 0
    assert out.read_text().startswith("time_s,speed,gain")


def test_stream_needs_streaming_firmware(client, core, elf_file):
    """Old firmware: starting a stream is refused."""
    core.device._factory = lambda **kw: FakeX2CScope(streaming=False, **kw)  # noqa: SLF001
    client.post("/api/connect", json={"elf_file": elf_file})
    assert client.get("/api/status").json()["streaming"] is False
    assert client.post("/api/stream/start", json={"channels": [{"name": "speed"}]}).status_code == HTTP_CONFLICT


def test_script_runs_with_injected_x2cscope(connected, core, tmp_path):
    """Scripts get the live instance and their print() output is published."""
    script = tmp_path / "s.py"
    source = ("v = x2cscope.get_variable('speed')\nprint('speed', v.get_value())\n"
              "print('owns', globals().get('x2cscope') is None, stop_requested())\n")
    outputs = []
    core.bus.subscribe(lambda t, p: outputs.append(p["text"]) if t == "script_output" else None)
    assert connected.post("/api/script/run", json={"path": str(script), "source": source}).status_code == HTTP_OK
    assert core.scripts.wait(WAIT_S)
    text = "".join(outputs)
    assert "speed 100" in text and "owns False False" in text and "exit code 0" in text
    assert script.read_text() == source


def test_script_stop_and_errors(connected, core, tmp_path):
    """Stop sets stop_requested(); exceptions and sys.exit() give the exit code."""
    loop = tmp_path / "loop.py"
    loop.write_text("import time\nwhile not stop_requested():\n    time.sleep(0.01)\nraise SystemExit(3)\n")
    connected.post("/api/script/run", json={"path": str(loop)})
    assert wait_for(lambda: core.scripts.running)
    connected.post("/api/script/stop")
    assert core.scripts.wait(WAIT_S) and core.scripts.exit_code == SCRIPT_EXIT
    bad = tmp_path / "bad.py"
    bad.write_text("1/0\n")
    connected.post("/api/script/run", json={"path": str(bad)})
    assert core.scripts.wait(WAIT_S) and core.scripts.exit_code == 1


def test_files_browser_and_upload(client, tmp_path, other_computer):
    """The file browser lists only the shared folders; uploads land in the upload folder."""
    (tmp_path / "a.elf").write_bytes(b"x")
    (tmp_path / "b.txt").write_text("x")
    roots = client.get("/api/files").json()["entries"]
    assert [e["path"] for e in roots] == [str(tmp_path.resolve())]
    listing = client.get("/api/files", params={"path": str(tmp_path), "kind": "elf"}).json()
    names = [e["name"] for e in listing["entries"]]
    assert "a.elf" in names and "b.txt" not in names
    assert client.get("/api/files", params={"path": str(tmp_path.parent)}).status_code == HTTP_FORBIDDEN
    r = client.post("/api/files/upload", params={"filename": "../../evil.elf"}, content=b"data")
    path = r.json()["path"]
    assert os.path.basename(path) == "evil.elf" and str(tmp_path.resolve()) in path
    assert client.post("/api/files/dialog", json={"mode": "open"}).status_code == HTTP_CONFLICT


def test_session_save_open_relative_paths(connected, core, tmp_path, elf_file):
    """Sessions store relative paths, so a moved project folder still works."""
    connected.post("/api/watch/items", json={"name": "speed", "unit": "rpm"})
    connected.put("/api/scope/config", json={"channels": [{"name": "gain"}]})
    project = tmp_path / "project"
    project.mkdir()
    moved_elf = project / "firmware.elf"
    os.replace(elf_file, moved_elf)
    core.device.params.elf_file = str(moved_elf)
    path = connected.post("/api/session/save", json={"path": str(project / "bench")}).json()["path"]
    assert path.endswith("bench.json")
    stored = json.loads(open(path, encoding="utf-8").read())
    assert stored["connection"]["elf_file_relative"] == "firmware.elf"
    moved = tmp_path / "moved"
    os.replace(project, moved)
    result = connected.post("/api/session/open", json={"path": str(moved / "bench.json")}).json()
    assert result["missing"] == []
    assert result["session"]["connection"]["elf_file"] == str(moved / "firmware.elf")
    assert result["session"]["watch"]["items"][0]["unit"] == "rpm"
    assert result["session"]["scope"]["channels"][0]["name"] == "gain"
    recent = connected.get("/api/session").json()["recent"]
    assert recent[0]["path"] == str(moved / "bench.json")


def test_session_reports_missing_files(client, tmp_path):
    """A session whose variable file is gone lists the paths that were tried."""
    path = tmp_path / "lost.x2cs.json"
    path.write_text(json.dumps({"format": "pyx2cscope-session", "version": 1,
                                "connection": {"elf_file": str(tmp_path / "gone.elf"),
                                               "elf_file_relative": "gone.elf"}}))
    result = client.post("/api/session/open", json={"path": str(path), "connect": True}).json()
    assert result["missing"][0]["key"] == "elf_file" and not result["status"]["connected"]


def test_dashboard_arm_limits_ramp_restore(connected, core):
    """Read/write by default; Read only refuses writes; limits, ramp, and Restore writes the original values back."""
    widget = connected.post("/api/dashboard/widgets", json={"name": "speed", "minimum": 0, "maximum": 500,
                                                            "ramp_rate": RAMP_RATE}).json()
    write = {"id": widget["id"], "value": NEW_SPEED}
    assert connected.get("/api/dashboard").json()["armed"] is True
    connected.post("/api/dashboard/disarm")
    assert connected.post("/api/dashboard/write", json=write).status_code == HTTP_CONFLICT
    connected.post("/api/dashboard/arm")
    assert connected.post("/api/dashboard/write", json={**write, "value": 600}).status_code == HTTP_UNPROCESSABLE
    assert connected.post("/api/dashboard/write", json=write).json()["ramp"] is True
    fake = core.device.x2cscope
    assert wait_for(lambda: fake.memory["speed"] == NEW_SPEED)
    assert len(fake.writes) > 1 and fake.writes[0][1] < NEW_SPEED   # intermediate values
    state = connected.post("/api/dashboard/restore").json()
    assert state["restored"] == ["speed"] and state["armed"] is True and state["changed"] == []
    assert fake.memory["speed"] == SPEED


def test_dashboard_write_with_gain_and_offset(connected, core):
    """A widget with gain and offset: value and limits in its units, the target gets the raw value."""
    gain, offset, shown = 0.5, 10.0, 60.0          # raw = (60 - 10) / 0.5 = 100
    widget = connected.post("/api/dashboard/widgets", json={"name": "speed", "maximum": 100,
                                                            "props": {"gain": gain, "offset": offset}}).json()
    connected.post("/api/dashboard/arm")
    assert connected.post("/api/dashboard/write", json={"id": widget["id"], "value": 120}).status_code == HTTP_UNPROCESSABLE
    assert connected.post("/api/dashboard/write", json={"id": widget["id"], "value": shown}).json()["target"] == SPEED
    assert core.device.x2cscope.memory["speed"] == SPEED


def test_reload_after_rebuild(connected, core, elf_file):
    """A changed variable file is reported and can be reloaded without disconnecting."""
    stat = os.stat(elf_file)
    os.utime(elf_file, (stat.st_atime, stat.st_mtime + 10))
    assert connected.get("/api/status").json()["elf_changed"] is True
    assert connected.post("/api/reload").json()["elf_changed"] is False
    assert core.device.connected


def test_command_line_files_are_shared(tmp_path, other_computer):
    """An ELF given with -e outside the shared folders can be used (its folder is shared)."""
    from pyx2cscope.app import launcher

    shared, other = tmp_path / "shared", tmp_path / "project"
    shared.mkdir()
    other.mkdir()
    elf = other / "fw.elf"
    elf.write_bytes(b"\x7fELF")
    core = AppCore(roots=[str(shared)], config_folder=str(tmp_path / "config"),
                   scope_factory=lambda **kw: FakeX2CScope(**kw))
    try:
        launcher._startup_actions(core, str(elf), "COM9", None)  # noqa: SLF001
        assert core.device.connected
        assert core.files.allowed(str(elf)) and not core.files.allowed(str(tmp_path / "x.elf"))
    finally:
        core.shutdown()


def test_remote_clients_get_no_native_dialog_in_desktop_mode(tmp_path):
    """In desktop mode only this computer gets native dialogs and every path."""
    from pyx2cscope.app.auth import LOCAL_REQUEST
    from pyx2cscope.app.files import FileAccess

    files = FileAccess(desktop=True, roots=[str(tmp_path)])
    files.dialog = lambda *a: "chosen"
    outside = str(tmp_path.parent / "elsewhere.elf")
    assert files.allowed(outside) and files.choose("open", "elf") == "chosen"
    token = LOCAL_REQUEST.set(False)
    try:
        assert not files.allowed(outside)
        with pytest.raises(RuntimeError):
            files.choose("open", "elf")
    finally:
        LOCAL_REQUEST.reset(token)


def test_dashboard_save_and_open(connected, core, tmp_path):
    """A dashboard layout is saved to its own file and loaded again (in Read/write, nothing changed yet)."""
    connected.post("/api/dashboard/widgets", json={"name": "speed", "maximum": 500, "ramp_rate": 10, "label": "Speed"})
    path = connected.post("/api/dashboard/save", json={"path": str(tmp_path / "bench")}).json()["path"]
    assert path.endswith(".x2cd.json")
    connected.put("/api/dashboard", json={"widgets": []})
    connected.post("/api/dashboard/disarm")
    state = connected.post("/api/dashboard/open", json={"path": path}).json()
    assert [w["label"] for w in state["widgets"]] == ["Speed"] and state["armed"] is True and state["changed"] == []
    other = tmp_path / "x.json"
    other.write_text("{}")
    assert connected.post("/api/dashboard/open", json={"path": str(other)}).status_code == HTTP_UNPROCESSABLE


def test_script_folder_lists_python_files(connected, core, tmp_path, other_computer):
    """The scripts of the session script's folder are listed for the dropdown."""
    for name in ("b.py", "a.py", "notes.txt"):
        (tmp_path / name).write_text("print(1)\n")
    connected.get("/api/script/file", params={"path": str(tmp_path / "b.py")})
    listing = connected.get("/api/script/folder").json()
    assert [os.path.basename(f) for f in listing["files"]] == ["a.py", "b.py"]
    assert connected.get("/api/script/folder", params={"folder": str(tmp_path.parent)}).status_code == HTTP_FORBIDDEN


def test_scope_export_csv_and_matlab(connected, core, tmp_path):
    """The capture is exported as CSV or MATLAB script, all of it or only the time range."""
    connected.put("/api/scope/config", json={"channels": [{"name": "speed"}, {"name": "buf[1]"}]})
    connected.post("/api/scope/start", json={"single": True})
    assert wait_for(lambda: core.scope.last is not None)
    samples = core.scope.last["samples"]
    csv_file = tmp_path / "c.csv"
    result = connected.post("/api/scope/export", json={"path": str(csv_file)}).json()
    assert result["samples"] == samples
    assert csv_file.read_text().splitlines()[0] == "time_s,speed,buf[1]"
    m_file = tmp_path / "c.m"
    last_t = core.scope.last["t0"] + (samples // 2) * core.scope.last["dt"]
    result = connected.post("/api/scope/export", json={"path": str(m_file), "t1": last_t}).json()
    assert result["samples"] == samples // 2 + 1
    text = m_file.read_text()
    assert "x2c.names = {'speed', 'buf[1]'};" in text
    assert "x2c.speed = [" in text and "x2c.buf_1 = [" in text


def test_matlab_names():
    """Variable names become valid, unique MATLAB fields."""
    from pyx2cscope.app.export import matlab_name

    used = set()
    assert matlab_name("motor.idq[0].q", used) == "motor_idq_0_q"
    assert matlab_name("motor.idq[0].q", used) == "motor_idq_0_q_2"
    assert matlab_name("1st", used) == "ch_1st"
    assert matlab_name("time", used) == "time_2"


def test_session_stream_channels_join_the_scope(core, tmp_path, elf_file):
    """A session of the separate Stream view: its channels become scope channels (Roll streams the scope)."""
    session = tmp_path / "old.x2cs.json"
    session.write_text(json.dumps({
        "format": "pyx2cscope-session", "version": 1, "name": "old",
        "connection": {"elf_file": elf_file, "interface": "serial", "port": "COM9"},
        "scope": {"channels": [{"name": "speed"}]},
        "stream": {"channels": [{"name": "speed"}, {"name": "gain"}], "auto_stream_sample_time": False},
    }))
    core.open_session(str(session), connect=False)
    assert [c.name for c in core.scope.config.channels] == ["speed", "gain"]
    assert core.scope.config.auto_sample_time is False


def test_old_config_uses_the_project_elf_of_its_folder(core, tmp_path, elf_file):
    """A configuration file of an earlier version names no ELF: the build of the project next to it is used."""
    project = tmp_path / "fw"
    (project / "out" / "FW").mkdir(parents=True)
    built = project / "out" / "FW" / "default.elf"
    built.write_bytes(open(elf_file, "rb").read())
    config = project / "pyX2Cscope_config.json"
    config.write_text(json.dumps({"watch_view": {"variables": ["speed"]}}))
    core.files.share_folder_of(str(config))
    result = core.open_session(str(config), connect=False)
    assert result["project_elf"] == str(built) and result["own_firmware"]
    assert os.path.samefile(core.device.params.elf_file, built)

    lone = tmp_path / "lone" / "pyX2Cscope_config.json"
    lone.parent.mkdir()
    lone.write_text(json.dumps({"watch_view": {"variables": ["speed"]}}))
    core.files.share_folder_of(str(lone))
    result = core.open_session(str(lone), connect=False)
    assert not result["project_elf"] and not result["own_firmware"]


def test_session_modified_and_revert(connected, core, tmp_path):
    """Changes after Save mark the session modified; Revert loads it from the file again."""
    connected.post("/api/watch/items", json={"name": "speed"})
    path = connected.post("/api/session/save", json={"path": str(tmp_path / "bench.json")}).json()["path"]
    assert core.session_modified is False
    connected.post("/api/watch/items", json={"name": "gain"})
    core._update_modified()
    assert core.status()["session_modified"] is True
    result = connected.post("/api/session/revert").json()
    assert [i["name"] for i in result["session"]["watch"]["items"]] == ["speed"]
    assert core.session_modified is False and core.session_path == path


def test_dashboard_file_modified_and_revert(connected, core, tmp_path):
    """After saving, a change marks the dashboard file modified; Revert loads it from the file again."""
    connected.post("/api/dashboard/widgets", json={"id": "w1", "name": "speed"})
    path = connected.post("/api/dashboard/save", json={"path": str(tmp_path / "bench")}).json()["path"]
    state = connected.get("/api/dashboard").json()
    assert state["file"] == path and state["file_modified"] is False
    connected.post("/api/dashboard/widgets", json={"id": "w2", "name": "gain"})
    assert connected.get("/api/dashboard").json()["file_modified"] is True
    result = connected.post("/api/dashboard/revert").json()
    assert [w["id"] for w in result["widgets"]] == ["w1"] and result["file_modified"] is False
