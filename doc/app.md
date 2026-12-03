# pyX2Cscope app

The pyX2Cscope app is one application for the desktop and for remote use, so each feature is built once
(issue #165).

| | Desktop | Remote (browser) |
|---|---|---|
| Start | `pyx2cscope` | `pyx2cscope -w` (port 5000, `-wp` to change) |
| Window | own window (pywebview) | any browser: `http://<host>:5000/` |
| Files | native file dialogs, files of this computer | built-in file browser of the folders the server shares (`--root`) |
| Dashboard | `pyx2cscope --dashboard`, or the **Dashboard** button | `http://<host>:5000/dashboard` |

Install it with:

```bash
pip install "pyx2cscope[app]"
```

The standalone executable `pyX2Cscope.exe` contains the app (`pyX2Cscope.exe`, `pyX2Cscope.exe -w`).

`--host 0.0.0.0` makes the server reachable from other devices; they need the access token, see
{ref}`app-remote-access`.

(app-remote-access)=

## Remote access and the access token

The server listens on `localhost` by default. With `--host 0.0.0.0` (or any address that is not loopback)
other computers can reach it, and they need an **access token**. Clients on the same computer (loopback:
the desktop window, a local or kiosk browser) need none.

The token is taken from, in this order:

1. `--token TOKEN`;
2. the environment variable `PYX2CSCOPE_TOKEN`;
3. a random token generated once and kept in the file `app_token` of the user configuration folder:
   `%LOCALAPPDATA%\Microchip\pyX2Cscope\app_token` on Windows, `~/.config/Microchip/pyX2Cscope/app_token`
   on Linux (`$XDG_CONFIG_HOME` is honored).

At start the server prints the token and ready-made addresses `http://<host>:5000/?token=...`.

- **Browser**: enter the token on the sign-in page, or open the `?token=` address once. The browser then
  keeps a cookie (HttpOnly, SameSite=Strict) for 30 days.
- **Programs**: send the header `Authorization: Bearer <token>`.

For every client, also on the same computer:

- changing requests and WebSockets from other web sites (`Origin` not matching `Host`) are refused;
- a server listening only on localhost answers only to loopback host names (protection against DNS
  rebinding).

Anyone with the token can write variables and run Python scripts on the computer running pyX2Cscope.
Give it only to people you trust and use `--host 0.0.0.0` only in a trusted network.

## Architecture

- **Backend** (`pyx2cscope/app`, Python): FastAPI on uvicorn. One connection to the target is shared by
  every window and browser. REST for settings and actions, a WebSocket (`/ws`) for live data. The stream
  samples are sent as binary messages. The API documentation is at `/docs` (OpenAPI), so other programs
  can use the same backend.
- **Frontend** (`frontend/`, Svelte + TypeScript, built with Vite, plots with uPlot). The built files are
  in the package (`pyx2cscope/app/static`); users do not need Node.js.

## Views

- **Connect**: variable file (ELF/YML/PKL), serial (AUTO or a port), TCP/IP or CAN; target information;
  the call rate of `X2Cscope_Update()` (time axis of scope and stream); sessions.
- **Watch**: variables and SFRs read periodically. Values with scaling, offset and unit, the raw value
  in decimal and hex. Writes use a control matching the type: switch for booleans and 1-bit fields, a list
  for enums, a number field otherwise (hex `0x..` and binary `0b..` accepted). Arrays expand to their
  elements. The range of the type is checked before writing.
- **Scope**: up to 8 channels with gain and offset, free-running or triggered (level, edge, delay),
  sample factor; **Single** or **Run**; CSV export. **Roll** shows the channels continuously with scope
  streaming (firmware with `X2Cscope_EnableStreaming()`).
- **Stream**: up to 8 variables streamed without a capture length. The upper plot shows a time window,
  the lower plot the whole recording. Drag or resize the window in the overview, zoom with the mouse
  wheel, select a range by dragging in the upper plot. **Follow** shows the newest samples. Lost samples
  break the lines. The recording is kept for up to one hour (setting **Keep**) and exported as CSV.
- **Script**: editor and output. Scripts follow the rules in {doc}`scripting_scripts`: they get
  `x2cscope` (the app's connection) and `stop_requested()`, and they run on the computer that runs
  pyX2Cscope. F5 or Ctrl+Enter runs, Ctrl+S saves.

**Ctrl+K** searches the variables of the firmware and adds them to the watch list. Alt+1 to Alt+5
switch the views.

## Sessions

A session file (`*.x2cs.json`) keeps the variable file, the connection, the watch list, scope and stream
settings, the dashboard and the script. Each file path is stored absolute and relative to the session
file, so a project folder that was moved or copied still opens. If the variable file is missing, the app
shows the paths it tried and lets you locate the file.

The app also restores the last state at the next start, and the Connect view lists the recent sessions.
When the variable file is rebuilt, a banner offers to reload it without disconnecting; watch list,
scope and dashboard are kept.

## Dashboard

The dashboard is its own page on the same backend: a second window, a second monitor or a tablet next
to the board shows only the controls, with the same connection.

- **Edit** places tiles on a grid (drag to move, the corner to resize). **Run** fixes the layout and
  is touch-friendly.
- The tile type follows the variable type: switch or LED (bool), buttons (enum), bits (bitfields),
  value with slider (numbers), bar chart (arrays). Gauge, trend and label can be chosen per tile.
  Every tile shows a short trend of the last values.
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
