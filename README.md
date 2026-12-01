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
  - Implement custom user interface, dashboards for embedded applications (QT, Tkinter, Web)

Detailed documentation is hosted at GitHub.io:
[https://x2cscope.github.io/pyx2cscope/](https://x2cscope.github.io/pyx2cscope/)

## Install

pyX2Cscope supports Python `3.10` to `3.15`.

Create a virtual environment and install pyx2cscope using the following commands (Windows):
```
python -m venv .venv
.venv\Scripts\activate
pip install "pyx2cscope[gui]"
```

### Install options

pyX2Cscope is split into the library and optional extras. Install only what you need:

| You want to | Install | Adds |
|---|---|---|
| Write scripts, automated tests or your own GUI | `pip install pyx2cscope` | Library only: X2CScope class, ELF parser, serial/CAN/TCP interfaces |
| Use the Qt desktop GUI | `pip install "pyx2cscope[qt]"` | PyQt5, pyqtgraph, numpy |
| Use the web GUI (browser, Raspberry Pi) | `pip install "pyx2cscope[web]"` | Flask, Flask-SocketIO |
| Use both GUIs | `pip install "pyx2cscope[gui]"` | `qt` + `web` |
| Run the scripts in `pyx2cscope/examples` or plot in your scripts | `pip install "pyx2cscope[examples]"` | numpy, matplotlib, pandas |

- Extras can be combined, e.g. `pip install "pyx2cscope[web,examples]"`.
- Keep the quotes: shells such as zsh or PowerShell would otherwise interpret the brackets.
- Starting a GUI whose extra is missing stops with the `pip install` command to run, e.g.
  `pip install "pyx2cscope[qt]"`. `pyx2cscope --help`, `--version` and `--vscode-task` work with the
  library alone.
- The standalone executable (`pyX2Cscope.exe`) needs no install: it contains both GUIs, numpy and
  matplotlib. Add other packages for scripts with `pyX2Cscope.exe --install <package>`.

Building your own GUI? [`pyx2cscope/examples/minimal_gui.py`](pyx2cscope/examples/minimal_gui.py) is a
small Tkinter starting point that runs with the library alone.

## Start GUI

To execute the Qt version (needs `[qt]` or `[gui]`), type:
```
   pyx2cscope
```
To execute the Browser based version (needs `[web]` or `[gui]`), type:

```
   pyx2cscope -w
```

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

