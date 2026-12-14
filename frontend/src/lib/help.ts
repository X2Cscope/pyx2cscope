// Built-in help topics of the command palette (short; the full documentation is doc/app.md).

export interface HelpTopic {
  id: string;
  title: string;
  keywords: string;
  body: string[];          // paragraphs
}

export const HELP: HelpTopic[] = [
  {
    id: "connect", title: "Connect to the target", keywords: "connect elf serial uart tcp can port auto baud",
    body: [
      "Connect view: choose the variable file (ELF, YML or PKL) of the firmware, then Serial, TCP/IP or CAN.",
      "Serial port AUTO tries every serial port and connects to the first one where an LNet device answers.",
      "When the firmware is rebuilt, a banner offers to reload the variables without disconnecting.",
    ],
  },
  {
    id: "watch", title: "Read and write variables (Watch)", keywords: "watch write value scaled scaling offset unit raw live sfr array change modify set",
    body: [
      "Add variables with Add in the Watch view or the Workspace. Live variables are read periodically (setting 'every').",
      "Click a value to write it, Enter writes, Esc cancels. You type the shown value; the app writes raw = (value - offset) / scaling. Hex 0x.. and binary 0b.. are raw values.",
      "After writing, the value is read back. 'the firmware changes this variable' means the firmware overwrote it right away (e.g. an ADC result or a counter).",
      "Arrays open with the arrow next to the name; SFRs (peripheral registers) are found with the SFRs switch of the variable search.",
    ],
  },
  {
    id: "scope", title: "Scope captures and trigger", keywords: "scope capture trigger single run delay sample factor channels",
    body: [
      "Up to 8 channels share the scope buffer on the target. Single captures once, Run captures again and again.",
      "Trigger: source channel, level (in the variable's units), rising or falling edge. A positive delay keeps that many samples before the trigger.",
      "Sample factor n stores every n-th call of X2Cscope_Update(): longer captures, lower resolution. The time axis uses the call rate set in Settings.",
    ],
  },
  {
    id: "roll", title: "Roll mode (scope streaming)", keywords: "roll stream continuous scrolling recording export history timeline",
    body: [
      "Roll draws the scope channels continuously: the trace scrolls through the window, like the roll mode of an oscilloscope. The whole recording is kept (Keep): the overview below shows it, drag the window there to look back; Live follows the newest samples again.",
      "The scope either captures or streams: Single, Run and Roll use the same channels, each button stops the other mode. Roll needs firmware built with scope streaming (X2CSCOPE_STREAMING 1 in X2Cscope.c).",
    ],
  },
  {
    id: "analysis", title: "Zoom, cursors, FFT and measurements", keywords: "zoom cursor fft spectrum thd harmonics rms measure xy math step response export matlab",
    body: [
      "Drag on the plot: zoom (a mostly horizontal drag zooms in time, a box zooms both axes). Wheel: zoom in time, Shift+wheel: move. Double-click or Reset: back to the whole data.",
      "Cursors: click to place A, then B; the table shows the values, Δt, 1/Δt and ΔY. Measure, FFT (window, dB, harmonics, THD), XY and step response work on the range A–B (shaded), or on the visible range without cursors.",
      "Export saves CSV or a MATLAB script (.m, data in the struct x2c): the whole data or the visible range.",
    ],
  },
  {
    id: "workbench", title: "Workspace", keywords: "workbench watch scope script together",
    body: [
      "Watch list and scope on one screen: change a variable and see the effect in the scope. Drag the bar between them to resize.",
      "The script bar on top runs and stops a script of the dropdown without leaving the screen; Edit opens it in the Script view.",
    ],
  },
  {
    id: "scripts", title: "Scripts", keywords: "script python run stop x2cscope stop_requested print folder",
    body: [
      "The dropdown lists the Python scripts of the folder; Edit code shows the code. Scripts run on the computer that runs pyX2Cscope.",
      "A script gets x2cscope (the app's connection) and stop_requested(). Check stop_requested() in loops so Stop works; do not disconnect the app's connection.",
    ],
  },
  {
    id: "sessions", title: "Sessions and old configuration files", keywords: "session save open recent config json earlier version pyx2cscope_config",
    body: [
      "A session keeps the variable file, connection, watch list, scope, stream, dashboard and script. The last state is restored at the next start.",
      "Open… also reads configuration files of earlier pyX2Cscope versions (pyx2cscope_config.json): their watch and scope variables are loaded. Save then writes a new session file.",
    ],
  },
  {
    id: "dashboard", title: "Dashboard", keywords: "dashboard widget read only read write arm restore ramp limit tablet",
    body: [
      "The dashboard opens in its own window or page (/dashboard). Edit places tiles, Run is for operating, also on tablets and phones.",
      "A dashboard opens in Read/write (three faders): the controls write to the target. Read only (eye) only shows values and refuses writes. Limits reject values outside min/max, a ramp rate moves slowly to the new value, Restore (clock-arrow button, or the Restore button widget) writes back every value changed since the dashboard was opened.",
      "Save and Open (in Edit) keep dashboards in their own files.",
    ],
  },
  {
    id: "remote", title: "Access from phones and other computers", keywords: "remote phone tablet qr password network external access login",
    body: [
      "Settings: set a password, then switch on 'Allow access from other computers'. Other devices open one of the listed addresses and sign in.",
      "The QR code button shows an address for a phone camera; the phone must be in the same network.",
      "Anyone with the password can write variables and run scripts on this computer. This computer needs no password.",
    ],
  },
  {
    id: "keys", title: "Keyboard shortcuts", keywords: "keyboard shortcut keys hotkey",
    body: [
      "Ctrl+K: this palette (actions and help). Alt+1 … Alt+5: Connect, Workspace, Watch, Scope, Script.",
      "Script view: F5 or Ctrl+Enter runs, Ctrl+S saves. Watch value: Enter writes, Esc cancels.",
    ],
  },
];
