"""Configuration files of earlier pyX2Cscope versions, opened as sessions.

Two formats are read:

- **v0.7.x** (Qt and web GUI, ``pyx2cscope_config.json``): ``watch_view`` and ``scope_view`` are lists of
  dicts (``variable``, ``sfr``, ``live``, ``scaling``, ``offset``, ``unit`` / ``trigger``, ``enable``,
  ``gain``, ``offset``), plus ``sample_control`` (``sampleTime``, ``sampleFreq`` in kHz) and
  ``trigger_control`` (``trigger_mode``, ``trigger_edge``, ``trigger_level``, ``trigger_delay``). The Qt GUI
  adds ``elf_file``, ``connection``, ``stream_view`` and ``script``.
- **v0.6 / v0.7.0** (Qt GUI): ``watch_view`` and ``scope_view`` are dicts of columns (``variables``,
  ``scaling``, ``offsets``, ``live``, ``sfr`` / ``variables``, ``trigger``, ``scale``, ``offset``, ``show``,
  ``trigger_variable``, ``trigger_level``, ``trigger_edge``, ``trigger_mode``, ``trigger_delay``,
  ``sample_time_factor``), with ``elf_file``, ``com_port``, ``baud_rate`` or ``connection``.

Both use ``value * scaling + offset`` (watch) and ``value * gain + offset`` (scope), like the app.
"""

from typing import Any, Dict, List, Optional

KHZ = 1000.0
DEFAULT_SAMPLE_FREQ_KHZ = 20.0
MAX_SCOPE_CHANNELS = 8
INTERFACES = {"UART": "serial", "SERIAL": "serial", "TCP/IP": "tcp", "TCP": "tcp", "CAN": "can"}


def is_legacy(data: Any) -> bool:
    """True if the data looks like a configuration file of an earlier version.

    Args:
        data: The parsed JSON file.
    """
    return isinstance(data, dict) and any(k in data for k in ("watch_view", "scope_view", "sample_control",
                                                             "trigger_control", "com_port"))


def _float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _column(data: dict, key: str, index: int, default):
    values = data.get(key) or []
    return values[index] if index < len(values) else default


def _watch(section) -> List[Dict[str, Any]]:
    items = []
    if isinstance(section, list):
        for entry in section:
            if isinstance(entry, dict) and entry.get("variable"):
                items.append({"name": str(entry["variable"]), "sfr": bool(entry.get("sfr", False)),
                              "live": bool(_int(entry.get("live", 1), 1)),
                              "scaling": _float(entry.get("scaling"), 1.0), "offset": _float(entry.get("offset"), 0.0),
                              "unit": str(entry.get("unit", "") or "")})
    elif isinstance(section, dict):
        for i, name in enumerate(section.get("variables") or []):
            if name:
                items.append({"name": str(name), "sfr": bool(_column(section, "sfr", i, False)),
                              "live": bool(_column(section, "live", i, True)),
                              "scaling": _float(_column(section, "scaling", i, 1), 1.0),
                              "offset": _float(_column(section, "offsets", i, 0), 0.0),
                              "unit": str(_column(section, "units", i, "") or "")})
    return items


def _scope(section, data: dict) -> Dict[str, Any]:
    channels, trigger_channel = [], ""
    trigger = {"enabled": False, "level": 0.0, "edge": "rising", "delay": 0}
    sample_time = 1
    if isinstance(section, list):
        for entry in section:
            if isinstance(entry, dict) and entry.get("variable"):
                channels.append({"name": str(entry["variable"]), "sfr": bool(entry.get("sfr", False)),
                                 "gain": _float(entry.get("gain"), 1.0), "offset": _float(entry.get("offset"), 0.0),
                                 "visible": bool(_int(entry.get("enable", 1), 1))})
                if _int(entry.get("trigger", 0), 0) and not trigger_channel:
                    trigger_channel = str(entry["variable"])
        control = data.get("trigger_control") or {}
        trigger.update(enabled=bool(_int(control.get("trigger_mode", 0), 0)),
                       level=_float(control.get("trigger_level"), 0.0),
                       edge="rising" if _int(control.get("trigger_edge", 1), 1) else "falling",
                       delay=_int(control.get("trigger_delay"), 0))
        sample_time = _int((data.get("sample_control") or {}).get("sampleTime"), 1)
    elif isinstance(section, dict):
        for i, name in enumerate(section.get("variables") or []):
            if name:
                channels.append({"name": str(name), "sfr": bool(_column(section, "sfr", i, False)),
                                 "gain": _float(_column(section, "scale", i, 1), 1.0),
                                 "offset": _float(_column(section, "offset", i, 0), 0.0),
                                 "visible": bool(_column(section, "show", i, True))})
                if _column(section, "trigger", i, False) and not trigger_channel:
                    trigger_channel = str(name)
        trigger_channel = str(section.get("trigger_variable") or trigger_channel)
        trigger.update(enabled=str(section.get("trigger_mode", "")).lower() in ("enable", "enabled", "1", "true"),
                       level=_float(section.get("trigger_level"), 0.0),
                       edge="falling" if str(section.get("trigger_edge", "")).lower() == "falling" else "rising",
                       delay=_int(section.get("trigger_delay"), 0))
        sample_time = _int(section.get("sample_time_factor"), 1)
    channels = channels[:MAX_SCOPE_CHANNELS]
    if trigger_channel not in [c["name"] for c in channels]:
        trigger_channel = channels[0]["name"] if channels else ""
    trigger["channel"] = trigger_channel
    if not trigger_channel:
        trigger["enabled"] = False
    return {"channels": channels, "trigger": trigger, "sample_time": max(1, sample_time)}


def _stream(section) -> Optional[Dict[str, Any]]:
    if not isinstance(section, dict):
        return None
    names = section.get("variables") or []
    sfrs = section.get("sfr") or []
    channels = [{"name": str(n), "sfr": bool(sfrs[i] if i < len(sfrs) else False)} for i, n in enumerate(names) if n]
    return {"channels": channels[:MAX_SCOPE_CHANNELS],
            "stream_sample_time": max(1, _int(section.get("stream_sample_time"), 1)),
            "auto_stream_sample_time": bool(section.get("auto_stream_sample_time", True))}


def _serial(params: dict) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if params.get("port"):
        out["port"] = str(params["port"])
    if params.get("baud_rate"):
        out["baud_rate"] = _int(params["baud_rate"], 115200)
    return out


def _tcp(params: dict) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if params.get("host"):
        out["host"] = str(params["host"])
    port = params.get("tcp_port", params.get("port"))   # older files use "port" for the TCP port
    if port:
        out["tcp_port"] = _int(port, 12666)
    return out


def _can(params: dict) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for old, new in (("bus_type", "can_bustype"), ("channel", "can_channel"), ("mode", "can_mode")):
        if params.get(old) not in (None, ""):
            out[new] = params[old]
    if params.get("baudrate"):
        out["can_baud_rate"] = _int(params["baudrate"], 500_000)
    for old, new in (("tx_id", "can_id_tx"), ("rx_id", "can_id_rx")):
        value = params.get(old)
        if value not in (None, ""):
            out[new] = int(value, 16) if isinstance(value, str) else int(value)   # hex text in the Qt GUI
    return out


def _connection(data: dict) -> Dict[str, Any]:
    connection: Dict[str, Any] = {}
    if data.get("elf_file"):
        connection["elf_file"] = str(data["elf_file"])
    params = dict(data.get("connection") or {})
    if not params and ("com_port" in data or "baud_rate" in data):
        params = {"interface": "UART", "port": data.get("com_port"), "baud_rate": data.get("baud_rate")}
    if params:
        interface = INTERFACES.get(str(params.get("interface", "UART")).upper(), "serial")
        connection["interface"] = interface
        connection.update({"serial": _serial, "tcp": _tcp, "can": _can}[interface](params))
    return connection


def convert(data: Dict[str, Any]) -> Dict[str, Any]:
    """Return a configuration file of an earlier version as a (partial) session.

    Only the sections present in the file are returned: a file without ``elf_file`` and connection keeps
    the current connection.

    Args:
        data: The parsed JSON file.

    Returns:
        Dict[str, Any]: Session sections (``connection``, ``watch``, ``scope``, ``stream``, ``settings``, ``script``).
    """
    session: Dict[str, Any] = {"legacy": True}
    connection = _connection(data)
    if connection:
        session["connection"] = connection
    if "watch_view" in data:
        session["watch"] = {"items": _watch(data["watch_view"])}
    if "scope_view" in data or "trigger_control" in data or "sample_control" in data:
        session["scope"] = _scope(data.get("scope_view") or [], data)
    stream = _stream(data.get("stream_view"))
    if stream is not None:
        session["stream"] = stream
    frequency = (data.get("sample_control") or {}).get("sampleFreq")
    # the Qt GUI of v0.7.x always wrote the default 20 kHz: only take over other values
    if frequency is not None and _float(frequency, 0) > 0 and _float(frequency, 0) != DEFAULT_SAMPLE_FREQ_KHZ:
        session["settings"] = {"update_frequency_hz": _float(frequency, 20) * KHZ}
    if data.get("script"):
        session["script"] = {"path": str(data["script"])}
    return session
