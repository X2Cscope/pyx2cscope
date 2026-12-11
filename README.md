<p align="center">
  <img src="https://raw.githubusercontent.com/X2Cscope/pyx2cscope/refs/heads/main/doc/images/pyx2cscope_logo.png" alt="pyX2Cscope Logo" width="250">
</p>

# pyX2Cscope
The pyx2cscope Python package communicates with X2Cscope enabled firmwares running on microcontrollers. Focusing real time control applications like motor control and power conversion.
- It allows user to:
  - Read - Write variables to the embedded target in runtime
  - Record and Plot fast, continuous signals from the target firmware
  - Implement Automated Unit Tests (TDD) and HIL tests for embedded development
  - Record data in run-time for AI models
  - Implement custom user interface, dashboards for embedded applications (the built-in app, or your own with Qt, Tkinter, web frameworks)

Detailed documentation is hosted at GitHub.io:
[https://x2cscope.github.io/pyx2cscope/](https://x2cscope.github.io/pyx2cscope/)

## Install

pyX2Cscope supports Python `3.10` to `3.15`.

Create a virtual environment and install pyx2cscope using the following commands (Windows):
```
python -m venv .venv
.venv\Scripts\activate
pip install "pyx2cscope[app]"
```

### Install options

pyX2Cscope is split into the library and optional extras. Install only what you need:

| You want to | Install | Adds |
|---|---|---|
| Write scripts, automated tests or your own GUI | `pip install pyx2cscope` | Library only: X2CScope class, ELF parser, serial/CAN/TCP interfaces |
| Use the pyX2Cscope app (desktop window or browser, Raspberry Pi) | `pip install "pyx2cscope[app]"` | FastAPI, uvicorn, numpy, pywebview |
| Run the scripts in `pyx2cscope/examples` or plot in your scripts | `pip install "pyx2cscope[examples]"` | numpy, matplotlib, pandas |

- Extras can be combined, e.g. `pip install "pyx2cscope[app,examples]"`.
- Keep the quotes: shells such as zsh or PowerShell would otherwise interpret the brackets.
- Starting the app without its extra stops with the hint `pip install "pyx2cscope[app]"`.
  `pyx2cscope --help`, `--version` and `--vscode-task` work with the library alone.
- The standalone Windows executable (`pyX2Cscope.exe`, on the GitHub releases page) needs no install: it
  contains the app. Add packages for scripts with `pyX2Cscope.exe --install <package>`, e.g.
  `--install matplotlib --with-deps`.
- Linux and the Raspberry Pi install with pip; see the
  [installation guide](https://x2cscope.github.io/pyx2cscope/install.html) for the desktop window on Linux
  and for running the Raspberry Pi as a service with a kiosk dashboard.

Building your own GUI? [`pyx2cscope/examples/minimal_gui.py`](pyx2cscope/examples/minimal_gui.py) is a
small Tkinter starting point that runs with the library alone.

## Start the app

To open the app in its own desktop window (needs `[app]`), type:
```
   pyx2cscope
```
To serve the same app to browsers on http://localhost:5000, type:

```
   pyx2cscope -w
```

No hardware at hand? `--demo` connects the app to a simulated motor drive and opens a demo dashboard that
uses every widget type (gauges, knobs, buttons, trends, X-Y plot, scope, data logger, script button and
more). In the browser, the watch list, scope and Script view (`http://localhost:5000/`) work with the
simulated target too:

```
   pyx2cscope --demo        # the demo dashboard in a window
   pyx2cscope --demo -w     # in the browser: the dashboard and every other view
```

The demo files are copied to the folder `demo` of the user configuration folder, so you can change and
save the dashboard (see the [demo dashboard](https://x2cscope.github.io/pyx2cscope/app.html#demo-dashboard)).

Other computers and phones can connect after you set a password and switch on
**Allow access from other computers** in the **Settings** view (it also shows QR codes of the addresses),
or with `pyx2cscope --set-password` and `-w --host 0.0.0.0` on headless systems. Clients on the same
computer need no password (see the [app documentation](https://x2cscope.github.io/pyx2cscope/app.html)).

## Basic scripting

```py
from pyx2cscope.x2cscope import X2CScope

# Option 1: Default UART with Auto-detect COM port (recommended for single device)
x2c_scope = X2CScope(elf_file="path/to/firmware.elf")

# Option 2: Specify COM port explicitly
# x2c_scope = X2CScope(port="COM8", elf_file="path/to/firmware.elf")

# Or import variables after instantiation
# x2c_scope.import_variables(r"..\..\tests\data\qspin_foc_same54.elf")

# Collect some variables
speed_reference = x2c_scope.get_variable("motor.apiData.velocityReference")
speed_measured = x2c_scope.get_variable("motor.apiData.velocityMeasured")

# Read the value of the "motor.apiData.velocityMeasured" variable from the target
print(speed_measured.get_value())
# Write a new value to the "motor.apiData.velocityReference" variable on the target
speed_reference.set_value(1000)
```

Check [Examples](https://github.com/X2Cscope/pyx2cscope/tree/main/pyx2cscope/examples) directory in the pyX2Cscope project to see common uses of this library.

## Development

[https://github.com/X2Cscope/pyx2cscope/tree/main/doc/development.md](https://github.com/X2Cscope/pyx2cscope/tree/main/doc/development.md)

