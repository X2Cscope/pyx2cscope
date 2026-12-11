"""Export of scope captures and stream recordings: CSV, or a MATLAB script (``.m``).

The MATLAB file defines one struct, so ``run('capture.m')`` (or opening it in MATLAB/Octave) gives::

    x2c.time        column vector, seconds
    x2c.names       {'motor.idq.q', ...}   the original variable names
    x2c.<field>     one column vector per channel (field = valid MATLAB name of the variable)
    x2c.info        description, date, sample count

Lost samples of a stream are not in the data; a gap shows as a jump in ``x2c.time``.
"""

import csv
import math
import re
import time
from typing import Dict, Optional, Sequence

FORMATS = ("csv", "m")
MATLAB_NAME_MAX = 63          # namelengthmax of MATLAB
VALUE_FORMAT = "{:.9g}"


def export_format(path: str, requested: Optional[str] = None) -> str:
    """Return ``"m"`` or ``"csv"``: the requested format, else from the file extension.

    Raises:
        ValueError: For an unknown format.
    """
    fmt = (requested or ("m" if path.lower().endswith(".m") else "csv")).lower()
    if fmt not in FORMATS:
        raise ValueError(f"unknown export format {fmt!r}, expected csv or m")
    return fmt


def matlab_name(name: str, used: set) -> str:
    """Return a valid, unique MATLAB field name for a variable name (``motor.idq[0].q`` -> ``motor_idq_0_q``)."""
    field = re.sub(r"[^0-9A-Za-z_]", "_", name).strip("_") or "ch"
    field = re.sub(r"_+", "_", field)
    if not field[0].isalpha():
        field = "ch_" + field
    field = field[:MATLAB_NAME_MAX]
    base, n = field, 2
    while field in used or field in ("time", "names", "info"):
        suffix = f"_{n}"
        field = base[:MATLAB_NAME_MAX - len(suffix)] + suffix
        n += 1
    used.add(field)
    return field


def _value(v) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return "NaN"
    return VALUE_FORMAT.format(v)


def _matlab_string(text: str) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def write_table(path: str, time_s: Sequence[float], columns: Dict[str, Sequence[float]], fmt: str = "csv",
                title: str = "pyX2Cscope") -> int:
    """Write time and channels as CSV or as a MATLAB script.

    Args:
        path: The file to write.
        time_s: Time of every sample in seconds.
        columns: Values per channel name, the same length as ``time_s``.
        fmt: ``"csv"`` or ``"m"``.
        title: First comment line of the MATLAB file (e.g. "scope capture").

    Returns:
        int: The number of samples written.
    """
    names = list(columns)
    n = len(time_s)
    if fmt == "m":
        used: set = set()
        fields = [matlab_name(name, used) for name in names]
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"% {title}, exported by pyX2Cscope {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("% Run this file (or open it in MATLAB / Octave): the data is in the struct x2c.\n")
            f.write("x2c = struct();\n")
            f.write(f"x2c.info = struct('title', {_matlab_string(title)}, 'date', "
                    f"{_matlab_string(time.strftime('%Y-%m-%d %H:%M:%S'))}, 'samples', {n});\n")
            f.write("x2c.names = {" + ", ".join(_matlab_string(name) for name in names) + "};\n")
            f.write("x2c.time = [\n")
            f.writelines(_value(t) + "\n" for t in time_s)
            f.write("];\n")
            for name, field in zip(names, fields):
                f.write(f"% {name}\nx2c.{field} = [\n")
                f.writelines(_value(v) + "\n" for v in columns[name])
                f.write("];\n")
        return n
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["time_s", *names])
        for i in range(n):
            writer.writerow([_value(time_s[i]), *(_value(columns[c][i]) for c in names)])
    return n


def time_range(time_s: Sequence[float], t0: Optional[float], t1: Optional[float]) -> range:
    """Indices of the samples with t0 <= time <= t1 (``None`` = no limit); ``time_s`` is sorted."""
    import bisect

    start = 0 if t0 is None else bisect.bisect_left(time_s, t0)
    end = len(time_s) if t1 is None else bisect.bisect_right(time_s, t1)
    return range(start, max(start, end))
