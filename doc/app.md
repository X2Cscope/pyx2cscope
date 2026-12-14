# pyX2Cscope app

The pyX2Cscope app connects to the target, reads and writes variables, records the scope, runs Python
scripts and shows dashboards. The same app runs in its own window and in browsers. Try it without
hardware with `pyx2cscope --demo` (see {ref}`demo-dashboard`); the pictures on this page show the demo.

![The dashboard of the demo](images/app_dashboard.jpg)

| | Desktop | Remote (browser) |
|---|---|---|
| Start | `pyx2cscope` | `pyx2cscope -w` (port 5000, `-wp` to change) |
| Window | own window (pywebview) | any browser: `http://<host>:5000/` |
| Files | native file dialogs, files of this computer | built-in file browser of the shared folders only (see {ref}`app-shared-folders`) |
| Dashboard | `pyx2cscope --dashboard`, or the **Dashboard** button | `http://<host>:5000/dashboard` |

Browsers on other computers always get the built-in file browser, also when the app runs as a desktop
window; native dialogs and unrestricted paths are only available on the computer that runs pyX2Cscope.

Install it with:

```bash
pip install "pyx2cscope[app]"
```

The standalone executable `pyX2Cscope.exe` contains the app (`pyX2Cscope.exe`, `pyX2Cscope.exe -w`).

Other computers and phones sign in with a password, see {ref}`app-remote-access`.

(app-remote-access)=

## Remote access and the password

The server listens on `localhost` by default. Clients on the same computer (loopback: the desktop window,
a local browser, a kiosk browser on a Raspberry Pi) need no password. Other computers sign in with a
**password**; while none is set, they are refused and the page explains how to set one.

**Set the password** in the **Settings** view (only on the computer that runs pyX2Cscope), or with
`pyx2cscope --set-password`, which asks twice, stores it and exits (for headless systems such as the
Raspberry Pi service). It needs at least 6 characters and is stored as a salted PBKDF2-SHA256 hash in
`app_password.json` of the user configuration folder: `%LOCALAPPDATA%\Microchip\pyX2Cscope` on Windows,
`~/.config/Microchip/pyX2Cscope` on Linux. Changing the password signs out every device.

**Allow access** in one of two ways:

- In the **Settings** view, switch on **Allow access from other computers** and choose a port (default
  5000). This works while the app runs, in the desktop window and in `-w` mode, and adds a second
  listener on all network addresses (`0.0.0.0`). The port must differ from the app's own port (with
  `-w` on 5000, choose e.g. 5001). The choice is kept in `app_settings.json` and comes back at the next
  start.
- Start with `-w --host 0.0.0.0`: the main server is reachable from other computers. At start it prints
  its addresses and whether a password is set.

The Settings view lists the addresses for other devices, IP addresses first because phones often cannot
resolve host names. The **QR code** button of an address shows a code that a phone in the same network
can scan; it then asks for the password.

- **Browser**: enter your name and the password on the sign-in page. The name is a nickname shown on the
  computer that runs pyX2Cscope, so it can tell the devices apart; there are no user accounts and nothing is
  logged. The browser then keeps a session cookie (HttpOnly,
  SameSite=Strict) for the **sign-in duration** set in Settings (12 hours by default, 1 hour to 30
  days). Afterwards the device asks for the password again, and an open live connection is closed.
  `/logout` signs out (the Settings view of a signed-in device has a **Sign out** link).
- **Programs**: `POST /login` with the form fields `name` and `password`, then send the returned cookie with every
  request.

While devices of other computers are signed in, the top bar of the computer that runs pyX2Cscope shows
**n remote devices** (only there, and only then). Settings lists them with name, address, browser,
sign-in time, expiry and whether a live connection is open. **Sign out** in a row ends the sign-in of that
device only (also after a restart of pyX2Cscope); **Sign out all devices** ends every sign-in at once. Both
keep the password. Changing the password also signs every device out. A second factor (2FA) is not
implemented; the password, the expiry and the sign-out are the protection, so use the access from other
computers only in a trusted network.

(app-shared-folders)=
### Shared folders

Other computers only see the shared folders of the computer that runs pyX2Cscope, in the built-in file
browser (ELF files, sessions, scripts, dashboards, uploads). The home folder is not shared. On the computer
that runs pyX2Cscope, the window and a browser (`-w`) use every file, like the user at the console. Shared are:

- the folder pyX2Cscope was started in, or the folders of `--root`;
- the folders added in **Settings → Access from other computers → Shared folders** (kept for the next start);
- the folders of the files in use: the ELF file of the connection, the session, the dashboard and the
  script, and the files given on the command line (`-e`, `--session`, `--dashboard`).

Settings lists them all with their source; only the computer that runs pyX2Cscope can add or remove the
folders of Settings. A whole drive (e.g. `C:\`) cannot be added. Scripts run on that computer with its
rights, so share folders and the password with care.

For every client, also on the same computer:

- changing requests and WebSockets from other web sites (`Origin` not matching `Host`) are refused;
- a server listening only on localhost answers only to loopback host names (protection against DNS
  rebinding).

Anyone with the password can write variables and run Python scripts on the computer running pyX2Cscope.
Give it only to people you trust and allow access from other computers only in a trusted network.

## Architecture

- **Backend** (`pyx2cscope/app`, Python): FastAPI on uvicorn. One connection to the target is shared by
  every window and browser. REST for settings and actions, a WebSocket (`/ws`) for live data. The stream
  samples are sent as binary messages. The API documentation is at `/docs` (OpenAPI), so other programs
  can use the same backend.
- **Frontend** (`frontend/`, Svelte + TypeScript, built with Vite, plots with uPlot). The built files are
  in the package (`pyx2cscope/app/static`); users do not need Node.js.

## Views

- **Connect**: variable file (ELF/YML/PKL), serial (AUTO or a port), TCP/IP or CAN; **Remote** opens a pyX2Cscope
  running on another computer (IP address and port, e.g. a Raspberry Pi started with `pyx2cscope -w --host 0.0.0.0`)
  in its own window, after signing in with its password; target information;
  **Program the target** (see below); sessions.

  ![Connect view](images/app_connect.jpg)

- **Workspace**: watch list and scope on one screen with a draggable divider. The watch list is compact;
  **Details** shows type, raw value, unit, scaling and offset. The script bar chooses a script file, runs and
  stops it, and shows the exit code and the last output line (click it for the whole output). It runs
  the saved file; **Edit** opens it in the Script view.

  ![Workspace: watch list, scope and script bar](images/app_workspace.jpg)

- **Watch**: variables and SFRs read periodically. Values with scaling, offset and unit, the raw value
  in decimal and hex. Click a value to write it (Enter writes, Esc cancels): a number in the shown units
  (scaling and offset are converted back to raw; hex `0x..` and binary `0b..` are raw values), a switch for
  booleans and 1-bit fields, a list for enums. Arrays expand to their elements. The range of the type is
  checked before writing. After writing, the value is read back; if the firmware changed it right away
  (e.g. an ADC result or a counter), the app shows "wrote X, target has Y: the firmware changes this
  variable".
- **Scope**: up to 8 channels with gain, offset and colour; trigger (level, edge, delay) and sample
  factor. Three buttons, all on the same channels:
  - **Single** (one capture) and **Run** (repeated captures) use the scope buffer and the trigger.
  - **Roll** streams the channels continuously (firmware built with `X2CSCOPE_STREAMING 1` in `X2Cscope.c`, no trigger)
    and keeps a recording (**Keep**, up to one hour): the plot shows the **Window**, the overview below
    the whole recording. Drag or resize the window in the overview to look back; **Live** follows the
    newest samples again. Lost samples break the lines. With **automatic sample factor** pyX2Cscope
    raises the factor in one step to what the link carries and lowers it again after 10 s without losses.
  - The scope either captures or streams: each button stops the other mode; the running one becomes
    **Stop**. While rolling, the channels cannot be changed.

  ![Scope view: a capture triggered on phase A, the trigger at time 0](images/app_scope.jpg)

  On the plot: drag to zoom (a flat drag zooms in time, a box both axes), the mouse wheel zooms in time,
  Shift+wheel moves, double-click or **Reset zoom** shows everything again. **Math** adds computed
  traces (A − B, A + B, A · B, A / B, √(A² + B²), moving average). **Reference lines** are drawn at set
  values. A triggered capture shows the trigger event as a dashed vertical line at time 0 (with edge, level
  and source); the delay (−50 … +50 samples) moves the capture around it. The tools below the plot work on the
  range between the cursors A and B (click the plot to place them, while any tool is open; the range is
  shaded), or on the visible range without cursors:

  | Tool | Shows |
  |---|---|
  | Cursors | click to place A and B: the values of every channel, ΔY, Δt and 1/Δt |
  | Measure | min, max, peak-to-peak, mean, RMS, AC RMS (ripple), frequency, duty cycle per channel |
  | FFT | amplitude spectrum (Hann, flat top or no window; dB or linear; frequency limit), fundamental, harmonics with % of the fundamental, THD |
  | XY | one channel against another, optionally with the same scale (e.g. alpha/beta currents) |
  | Step | step response: initial and final value, rise time 10–90 %, overshoot, settling time to ± n % |

  **Export** saves CSV or a MATLAB script (`.m`; running it creates the struct `x2c` with `time`,
  `names` and one field per channel), all data or the visible range. Exported values are scaled with gain
  and offset, as in the plot. Sessions of earlier versions with a separate Stream view: their stream
  channels are added to the scope channels.
- **Script**: a dropdown lists the Python scripts in the folder of the current script (or of the
  variable file); **Other folder…** picks one elsewhere. The code is hidden at first, **Edit code** shows
  it. Run, Stop and the output are always visible. Scripts follow the rules in {doc}`scripting_scripts`:
  they get `x2cscope` (the app's connection) and `stop_requested()`, and they run on the computer that
  runs pyX2Cscope. F5 or Ctrl+Enter runs, Ctrl+S saves.

  ![Script view: the output of the demo's speed step test](images/app_script.jpg)

- **Settings**: the call rate of `X2Cscope_Update()` (time axis of scope and stream), the theme, the
  password and the access from other computers with the addresses and QR codes (see
  {ref}`app-remote-access`), the programmer tool, and **Updates**.
- **Updates**: at start pyX2Cscope looks for a newer version (PyPI for a pip installation, the GitHub
  release for the executable), as often as set in Settings: at every start, once a week (default), once a
  month or never. A newer version opens a dialog: **Install**, **Later** or **Skip this version**; the first
  time it also asks whether updates may be installed automatically. A pip installation runs
  `python -m pip install --upgrade "pyx2cscope[app]==<version>"` with the Python that runs pyX2Cscope;
  **Restart now** starts the new version. The executable downloads the release zip and replaces its files
  when pyX2Cscope closes, then starts again (files you keep in its folder, such as `config.ini`, stay). A
  source checkout only reports new versions. Only the computer that runs pyX2Cscope can install updates or
  change these settings. Without network the check is skipped. The window title shows the version.

The navigation lists Connect, Workspace, Watch, Scope and Script; Dashboard and Settings are at
the bottom. Alt+1 to Alt+5 switch between the first five views. Every start opens the Connect view. **Ctrl+K** (or **Help** in the top bar) opens a search of actions and help topics: go to a view,
switch dark/light, connect, capture, run the script, open or save a session, and short explanations
(e.g. writing scaled values, Roll and Stream, old configuration files, access from phones). The
sun/moon button in the top bar switches between dark and light.

At the first start a short **tour** highlights the views on the left and the controls of the top bar one
after the other (→ and ← or the buttons, Esc ends it). Start it again with Ctrl+K → "Tour" or with
**Tour of the app** in Settings.

On a phone (narrow screen) the navigation moves to the bottom, the panels are stacked (in the Scope view
the plot comes first), the watch list is compact and the dashboard shows its tiles in one column.

## Programming the target

**Program the target** in the Connect view programs the firmware image (HEX file) into the device, so a
rebuilt firmware can be flashed and watched in one place. pyX2Cscope runs one of these tools:

- the **MPLAB CLI** (`npm install -g @mplab/cli`, command `mplab target program`); it can also list the
  connected programmers (**Detect**);
- **MPLAB IPE** (`ipecmd`, installed with MPLAB X), if the MPLAB CLI is not installed.

**Settings > Programmer** chooses the tool and its path (automatic by default). The HEX file, the device
(e.g. `dsPIC33CK256MP508`), the programmer (tool id such as `pkob4`, `pickit5`, `icd5`) and its serial
number are stored in the session. Empty fields are taken from the firmware project of the variable file:
`.vscode/<project>.mplab.json` (MPLAB extension for VS Code) or `nbproject/configurations.xml` (MPLAB X);
the HEX file is the one next to the ELF file.

**Power the target from the programmer** is only for boards without their own supply (starter kits and
Curiosity boards power themselves). The MPLAB CLI powers the target at the device's default voltage; with
MPLAB IPE a voltage between 1.8 V and 5.5 V can be entered (0 V: device default).

Programming erases the device and asks for confirmation first. The connection is closed while the
programmer runs (it resets the target), and opened again afterwards if it was open. In the list of recent
sessions, **Open** opens a session and **Program** opens it and programs its HEX file; with **Connect when
opening** (above the list, on by default) both connect afterwards and show the Workspace. Double-click a
row to open it. Only the
computer that runs pyX2Cscope can program; signed-in computers and phones cannot.

## Sessions

A session file (`*.json`) keeps the variable file, the connection, the watch list, scope and stream
settings, the dashboard, the script and the program settings. Session files are recognised by their
content, not by the name (`*.x2cs.json` files of the development versions open as well). Each file path is stored absolute and relative to the session
file, so a project folder that was moved or copied still opens. If the variable file is missing, the app
shows the paths it tried and lets you locate the file.

**Open…** also reads the configuration files of earlier pyX2Cscope versions (`pyx2cscope_config.json`
of the Qt and web GUIs, v0.6 and later): their watch and scope variables, trigger and sample factor are
loaded. The variable file is the build of the firmware project in the folder of the file
(`.vscode/*.mplab.json`, `out/` or `*.X/dist/`); without one, the current connection stays. Variables that
are not in the variable file are listed. pyX2Cscope then asks whether to **update the file to the new
format**: it is rewritten in place (no copy is kept), keeps everything a session keeps, and Save writes to
it from then on. Earlier pyX2Cscope versions cannot read an updated file. Without updating, the file stays
unchanged and the first Save asks for a new file.

The app also restores the last state at the next start, and the Connect view lists the recent sessions.
When the variable file is rebuilt, a banner offers to reload it without disconnecting; watch list,
scope and dashboard are kept.

## Dashboard

The dashboard is its own page on the same backend: a second window, a second monitor or a tablet next
to the board shows only the controls, with the same connection.

- The pencil (**Edit**) opens the editor, the play button (**Run**) fixes the layout and is touch-friendly. In Run, the fullscreen button
  (or F11) shows only the widgets on the whole screen; moving the mouse or touching the screen shows a
  small bar with the connection, **Read only / Read/write** and **Exit fullscreen** (or press Esc). In
  Read only a blue frame runs around the screen. **Add** shows the widgets
  by category:

  | Category | Widgets |
  |---|---|
  | Values | **Variable**: the control follows the type: switch or LED (bool), buttons (enum), bits (bit fields), value with slider and input (numbers), bars (arrays); also "value only" or "value + trend". Short trend of the last values |
  | Indicators | **Numeric display** (plain or 7-segment look), **Gauge** (270° arc or semicircle, ticks), **Bar** (horizontal or vertical, zero line), **LED / lamp** (on when not 0, above a threshold or when a bit is set; colours, text, blinking). Numeric, gauge and bar turn amber and red at the warning and critical limits (above and below) |
  | Controls | **Knob** (drag, mouse wheel or arrow keys; writes when released), **Push button** (write a value, toggle between two values, or momentary: one value while pressed, another on release), **Restore button** (reset: writes back the values changed since Read/write was switched on), **Script button** (runs a Python script like the Script view: Start only, or Start / Stop; shows the last output line and the exit code; needs Read/write, one script at a time) |
  | Plots | **Trend** (up to 8 variables over a time span), **X-Y plot** (two variables against each other with a fading trail, e.g. alpha/beta currents; optional equal scale) |
  | Scope | **Scope plot** (the channels of the latest capture, all or a choice) and **Scope control** (Single, Run, Stop, trigger on/off, source, level, edge, sample factor). The channels are set in the Scope view |
  | Data | **Data logger**: writes variables (or every dashboard variable) to a CSV file at a fixed sample period; new file per start, overwrite or append; comma, semicolon or tab; decimal point or comma for European Excel. Missed samples are skipped and counted, the file starts with a UTF-8 BOM. The logging runs in the backend |
  | Layout | **Text**, **Group** (a frame with a title, behind other widgets), **SVG picture** (embedded in the dashboard; shown as an image, scripts in the SVG do not run) |

  Every widget has a settings dialog (pencil): label, unit, limits, decimals, thresholds and colours
  (accent, background, text, or the theme's default), a frameless option, and for writing widgets the
  ramp rate and "ask before writing".
- **Layout** (gear button): a 12-column **grid**, which adapts to the window and shows one column on
  phones, or a **free canvas** in pixels with a snap grid, e.g. to place values on an SVG picture of the
  board. The free canvas is scaled down to fit narrow windows. Switching converts the positions.
  The same dialog sets how often the variables are read.
- Editing: click to select, Ctrl+click to add, drag a frame on the background to select several. Drag to
  move (all selected widgets together; Alt ignores the snap of the free canvas), the corner to resize.
  The toolbar aligns (left, center, right, top, middle, bottom) to the widget clicked last, distributes
  three or more, gives the same width or height, and brings to the front or back. Settings changed in the
  dialog can be applied to all selected widgets of the same type. Keys: arrows move (Shift: one snap
  step), Ctrl+arrows resize, Ctrl+Z / Ctrl+Y undo and redo, Ctrl+C / Ctrl+X / Ctrl+V / Ctrl+D copy, cut,
  paste (also into another dashboard window), duplicate, Del deletes, Ctrl+A selects all, Esc clears.
- The header shows the name of the dashboard file (the path in the tooltip), a dot while it differs from the file, **Save** (Ctrl+S) and **Revert** (load the file again), as the main window does for sessions.
- The session keeps the dashboard. **Save** writes it to its own file (`*.x2cd.json`; **Save as…** in Edit for another file) with
  the layout, the scope settings (if a scope widget uses them) and the connection; **Open** loads a
  dashboard file (or the dashboard of a session file), for example one per test bench. A dashboard opens
  in Read/write; if not connected, it connects with the connection of the file. Start a dashboard
  directly with `pyx2cscope --dashboard motor.x2cd.json` (see {doc}`cli`). Without a connection the
  dashboard shows a **Connect** button. In a dashboard file, a relative path of a script button or a data
  logger file is relative to the folder of the dashboard file, so a dashboard can be copied together with
  its scripts.
- Safety, enforced by the backend:
  - **Read/write** (three faders, the default) lets the controls write to the target; **Read only** (eye),
    switched in the header, only shows values and refuses every write, e.g. to protect a running test;
  - each tile has a minimum and maximum; values outside are rejected;
  - with a **ramp rate**, the value moves to the new target at that rate (units per second);
  - **Restore** (the clock-arrow button in the header, with the number of changed values, or a **Restore
    button** widget) writes back every value changed since the dashboard was opened (or Read/write was
    switched on again): a reset after trying setpoints, gains or modes.

(demo-dashboard)=
### Demo dashboard

`pyx2cscope --demo` shows the dashboard without hardware: the app connects to a simulated motor drive
and opens a demo dashboard that uses every widget type. In the window only the dashboard opens; with
`pyx2cscope --demo -w` the browser shows the dashboard at `http://localhost:5000/dashboard` and every other
view at `http://localhost:5000/`, so the watch list, the scope (triggered captures and Roll) and the Script
view can be tried on the simulated target too.

![The whole demo dashboard: controls, indicators, trend and X-Y plot, scope, data logger, script and restore buttons](images/app_dashboard_full.jpg)

| Variable | Meaning |
|---|---|
| `motor.enable` | 1 runs the motor (the state goes from `MOTOR_STARTING` to `MOTOR_RUNNING`) |
| `motor.speedReference`, `motor.jog` | speed reference in rpm; `motor.jog` adds 500 rpm while it is 1 |
| `motor.speedMeasured` | follows the reference; `motor.kp` sets how fast, `motor.loadTorque` drops it a little |
| `motor.iabc`, `motor.ialpha`, `motor.ibeta`, `motor.id`, `motor.iq` | phase currents in mA and the current vector in A |
| `motor.vdc`, `motor.temperature` | the bus voltage sags and the temperature rises with the current |
| `motor.state`, `motor.faultFlags` | above 85 °C (or 14 A) a fault bit is set and the motor stops; write 0 to the flags to clear it |
| `app.counter`, `app.userLed`, SFR `LATE` | 100 Hz counter; `LATE` bit 3 is a heartbeat LED, bit 5 follows `app.userLed` |

The scope samples a 20 kHz control loop; the demo dashboard triggers on phase A. The script button runs a
speed step test that restores the original values at the end.

The demo files (`demo.x2cd.json`, `demo_script.py` and the CSV files of the data logger) are copied to the
folder `demo` of the user configuration folder (`%LOCALAPPDATA%\Microchip\pyX2Cscope` on Windows,
`~/.config/Microchip/pyX2Cscope` on Linux). Changes saved there are kept; delete the folder to get the
original files back. `pyx2cscope --demo --dashboard my.x2cd.json` opens another dashboard on the simulated
target. The demo does not change the session the app restores at the next normal start.

## Developing the frontend

```bash
cd frontend
npm install
npm run dev      # hot reload on http://localhost:5173, API forwarded to a backend on port 5000
npm run check    # type check
npm test         # unit tests
npm run build    # writes pyx2cscope/app/static (commit it)
```

Start the backend for `npm run dev` with `pyx2cscope -w`.
