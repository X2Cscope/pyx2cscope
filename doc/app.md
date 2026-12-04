# pyX2Cscope app

The pyX2Cscope app is one application for the desktop and for remote use, so each feature is built once
(issue #165).

| | Desktop | Remote (browser) |
|---|---|---|
| Start | `pyx2cscope` | `pyx2cscope -w` (port 5000, `-wp` to change) |
| Window | own window (pywebview) | any browser: `http://<host>:5000/` |
| Files | native file dialogs, files of this computer | built-in file browser of the folders the server shares (`--root`, and the folders of `-e` and `--session`) |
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

- **Browser**: enter the password on the sign-in page. The browser then keeps a session cookie (HttpOnly,
  SameSite=Strict) for 30 days. `/logout` signs out.
- **Programs**: `POST /login` with the form field `password`, then send the returned cookie with every
  request.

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
- **Workbench**: watch list and scope on one screen with a draggable divider. The watch list is compact;
  **Details** shows raw value, unit, scaling and offset. The script bar chooses a script file, runs and
  stops it, and shows the exit code and the last output line (click it for the whole output). It runs
  the saved file; **Edit** opens it in the Script view.
- **Watch**: variables and SFRs read periodically. Values with scaling, offset and unit, the raw value
  in decimal and hex. Click a value to write it (Enter writes, Esc cancels): a number in the shown units
  (scaling and offset are converted back to raw; hex `0x..` and binary `0b..` are raw values), a switch for
  booleans and 1-bit fields, a list for enums. Arrays expand to their elements. The range of the type is
  checked before writing. After writing, the value is read back; if the firmware changed it right away
  (e.g. an ADC result or a counter), the app shows "wrote X, target has Y: the firmware changes this
  variable".
- **Scope**: up to 8 channels with gain and offset, free-running or triggered (level, edge, delay),
  sample factor; **Single** or **Run**; CSV export. **Roll** draws the channels continuously, scrolling
  through a fixed time window like the roll mode of an oscilloscope. It uses scope streaming like the
  Stream view (firmware with `X2Cscope_EnableStreaming()`; only one stream at a time); the Stream view
  keeps the whole recording to look back and export.
- **Stream**: up to 8 variables streamed without a capture length. The upper plot shows a time window,
  the lower plot the whole recording. Drag or resize the window in the overview, zoom with the mouse
  wheel, select a range by dragging in the upper plot. **Follow** shows the newest samples. Lost samples
  break the lines. The recording is kept for up to one hour (setting **Keep**) and exported as CSV.
- **Script**: a dropdown lists the Python scripts in the folder of the current script (or of the
  variable file); **Other folder…** picks one elsewhere. The code is hidden at first, **Edit code** shows
  it. Run, Stop and the output are always visible. Scripts follow the rules in {doc}`scripting_scripts`:
  they get `x2cscope` (the app's connection) and `stop_requested()`, and they run on the computer that
  runs pyX2Cscope. F5 or Ctrl+Enter runs, Ctrl+S saves.
- **Settings**: the call rate of `X2Cscope_Update()` (time axis of scope and stream), the theme, the
  password and the access from other computers with the addresses and QR codes (see
  {ref}`app-remote-access`).

The navigation lists Connect, Workbench, Watch, Scope, Stream and Script; Dashboard and Settings are at
the bottom. Alt+1 to Alt+6 switch between the first six views. **Ctrl+K** (or **Help** in the top bar) opens a search of actions and help topics: go to a view,
switch dark/light, connect, capture, run the script, open or save a session, and short explanations
(e.g. writing scaled values, Roll and Stream, old configuration files, access from phones). The
sun/moon button in the top bar switches between dark and light.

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
programmer runs (it resets the target), and opened again afterwards if it was open. For a recent session,
**Program & connect** opens the session, programs its HEX file, connects and shows the Workbench. Only the
computer that runs pyX2Cscope can program; signed-in computers and phones cannot.

## Sessions

A session file (`*.x2cs.json`) keeps the variable file, the connection, the watch list, scope and stream
settings, the dashboard, the script and the program settings. Each file path is stored absolute and relative to the session
file, so a project folder that was moved or copied still opens. If the variable file is missing, the app
shows the paths it tried and lets you locate the file.

**Open…** also reads the configuration files of earlier pyX2Cscope versions (`pyx2cscope_config.json`
of the Qt and web GUIs, v0.6 and later): their watch and scope variables, trigger and sample factor are
loaded. If the file has no variable file in it, the current connection stays. Variables that are not in
the variable file are listed. **Save** then writes a new session file; the old file is not changed.

The app also restores the last state at the next start, and the Connect view lists the recent sessions.
When the variable file is rebuilt, a banner offers to reload it without disconnecting; watch list,
scope and dashboard are kept.

## Dashboard

The dashboard is its own page on the same backend: a second window, a second monitor or a tablet next
to the board shows only the controls, with the same connection.

- **Edit** opens the editor, **Run** fixes the layout and is touch-friendly. **Add** shows the widgets
  by category:

  | Category | Widgets |
  |---|---|
  | Values | **Variable**: the control follows the type: switch or LED (bool), buttons (enum), bits (bit fields), value with slider and input (numbers), bars (arrays); also "value only" or "value + trend". Short trend of the last values |
  | Indicators | **Numeric display** (plain or 7-segment look), **Gauge** (270° arc or semicircle, ticks), **Bar** (horizontal or vertical, zero line), **LED / lamp** (on when not 0, above a threshold or when a bit is set; colours, text, blinking). Numeric, gauge and bar turn amber and red at the warning and critical limits (above and below) |
  | Controls | **Knob** (drag, mouse wheel or arrow keys; writes when released), **Push button** (write a value, toggle between two values, or momentary: one value while pressed, another on release), **Script button** (runs a Python script like the Script view: Start only, or Start / Stop; shows the last output line and the exit code; needs Arm, one script at a time) |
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
- The session keeps the dashboard. In **Edit**, **Save** writes it to its own file (`*.x2cd.json`) with
  the layout, the scope settings (if a scope widget uses them) and the connection; **Open** loads a
  dashboard file (or the dashboard of a session file), for example one per test bench. Opening disarms
  the dashboard; if not connected, it connects with the connection of the file. Start a dashboard
  directly with `pyx2cscope --dashboard motor.x2cd.json` (see {doc}`cli`). Without a connection the
  dashboard shows a **Connect** button.
- Safety, enforced by the backend:
  - writes are only accepted while the dashboard is **armed**;
  - each tile has a minimum and maximum; values outside are rejected;
  - with a **ramp rate**, the value moves to the new target at that rate (units per second);
  - **Restore** writes back every value changed since arming, then disarms.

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
