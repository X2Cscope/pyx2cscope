"""Stream scope channels continuously and save them to a CSV file.

Needs firmware with scope streaming (X2Cscope library, X2CSCOPE_STREAMING 1 in X2Cscope.c). Runs unchanged
as a plain Python program and in the Script view of the pyX2Cscope app.

The ELF file and the connection (COM port or IP address) are read from config.ini.
"""

import csv
import os
import time

from pyx2cscope.utils import get_com_port, get_elf_file_path, get_host_address
from pyx2cscope.x2cscope import X2CScope

CHANNEL_VARS = ["mcApp.motorInputs.measurePot", "mcApp.motorInputs.measureCurrent.Ia_actual"]  # adapt
UPDATE_FREQUENCY_HZ = 20_000    # call rate of X2Cscope_Update() in the firmware
STREAM_SAMPLE_TIME = 10         # stream every 10th update: 2 kHz
DURATION_S = 5.0
POLL_S = 0.1

owns_connection = globals().get("x2cscope") is None
if owns_connection:
    host = get_host_address()
    if host:
        x2cscope = X2CScope(elf_file=get_elf_file_path(), host=host)
    else:
        x2cscope = X2CScope(elf_file=get_elf_file_path(), port=get_com_port())
stop_requested = globals().get("stop_requested", lambda: False)

if not x2cscope.supports_streaming():
    raise SystemExit("The firmware does not support scope streaming (X2CSCOPE_STREAMING 1 in X2Cscope.c).")

out_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stream.csv")
samples = lost = 0
try:
    variables = []
    for name in CHANNEL_VARS:
        variable = x2cscope.get_variable(name)
        if variable is None:
            raise SystemExit(f"Variable '{name}' not found in the ELF file.")
        variables.append(variable)

    stream = x2cscope.start_stream(variables, stream_sample_time=STREAM_SAMPLE_TIME,
                                   update_frequency_hz=UPDATE_FREQUENCY_HZ)
    print(f"Streaming {len(CHANNEL_VARS)} channels at {UPDATE_FREQUENCY_HZ / STREAM_SAMPLE_TIME:.0f} Hz "
          f"(ring {stream.status.ring_samples} samples)")
    with open(out_file, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time_s", *CHANNEL_VARS])
        end = time.time() + DURATION_S
        while time.time() < end and not stop_requested():
            time.sleep(POLL_S)
            data = x2cscope.get_stream_data()
            for i, t in enumerate(data.time):
                writer.writerow([t, *(data.channels[name][i] for name in CHANNEL_VARS)])
            samples += len(data)
            lost += data.lost
            if data.stopped:
                print(f"Stream ended: {data.stop_reason}")
                break
        x2cscope.stop_stream()
        data = x2cscope.get_stream_data()
        for i, t in enumerate(data.time):
            writer.writerow([t, *(data.channels[name][i] for name in CHANNEL_VARS)])
        samples += len(data)
        lost += data.lost
    print(f"Saved {samples} samples ({lost} lost) to {out_file}")
finally:
    x2cscope.stop_stream()
    if owns_connection:
        x2cscope.disconnect()
