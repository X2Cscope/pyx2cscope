"""Speed step test for the pyX2Cscope demo (the script button of the demo dashboard).

Runs the motor of ``pyx2cscope --demo`` through a few speed steps, prints the measured speed after each
step and restores the original values at the end, also after an error or Stop. It follows the rules for
scripts: it uses the app's connection when it runs in the app and creates its own otherwise (a target
with the same variable names, set up in config.ini).
"""

import time

from pyx2cscope.utils import get_elf_file_path
from pyx2cscope.x2cscope import X2CScope

ENABLE = "motor.enable"
REFERENCE = "motor.speedReference"
MEASURED = "motor.speedMeasured"
STEPS_RPM = [500, 1500, 2500, 1000]
SETTLE_S = 2.0                  # time per step
POLL_S = 0.1

# Reuse the instance injected by the Script view or the script button, otherwise create our own
owns_connection = globals().get("x2cscope") is None
if owns_connection:
    x2cscope = X2CScope(elf_file=get_elf_file_path())
stop_requested = globals().get("stop_requested", lambda: False)


def get_var(name):
    """Return a variable or stop the script with a clear message."""
    var = x2cscope.get_variable(name)
    if var is None:
        raise SystemExit(f"Variable '{name}' not found: run this script with pyx2cscope --demo.")
    return var


def wait(seconds):
    """Wait in short slices, so Stop ends the script at once."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if stop_requested():
            raise SystemExit("Stopped by user.")
        time.sleep(POLL_S)


enable, reference, measured = get_var(ENABLE), get_var(REFERENCE), get_var(MEASURED)
original = {ENABLE: enable.get_value(), REFERENCE: reference.get_value()}
try:
    enable.set_value(1)
    for target in STEPS_RPM:
        reference.set_value(target)
        wait(SETTLE_S)
        speed = measured.get_value()
        print(f"reference {target:5d} rpm -> measured {speed} rpm (error {target - speed:+d} rpm)")
    print("Step test done.")
finally:
    # leave the target as it was
    reference.set_value(original[REFERENCE])
    enable.set_value(original[ENABLE])
    print(f"Restored {REFERENCE} = {original[REFERENCE]}, {ENABLE} = {original[ENABLE]}")
    if owns_connection:
        x2cscope.disconnect()
