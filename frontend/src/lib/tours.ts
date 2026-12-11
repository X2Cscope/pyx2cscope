// Texts of the guided tours. Each `target` is a `data-tour` attribute in the views (tours.test.ts checks
// that every target exists in the sources).

import type { TourStep } from "./tour.svelte";

export const NAVIGATION_TOUR: TourStep[] = [
  { target: "nav-logo", title: "Welcome to pyX2Cscope",
    text: "This short tour shows the views on the left and the controls at the top. Use → and ← or the buttons; Esc ends it. Start it again any time with Ctrl+K → \"Tour\"." },
  { target: "nav-connect", title: "Connect", keys: "Alt+1",
    text: "Choose the variable file (ELF) and the interface: serial, TCP/IP or CAN, or Remote for a pyX2Cscope on another computer. Open recent sessions, and program the firmware into the target." },
  { target: "nav-workbench", title: "Workspace", keys: "Alt+2",
    text: "Watch list and scope on one screen, with the script bar. The divider between them can be dragged." },
  { target: "nav-watch", title: "Watch", keys: "Alt+3",
    text: "Read variables and SFRs periodically. Click a value to write it; scaling, offset and unit are applied." },
  { target: "nav-scope", title: "Scope", keys: "Alt+4",
    text: "Up to 8 channels: Single or Run captures with trigger, or Roll to record them continuously with a timeline. Zoom, cursors, FFT, measurements, CSV / MATLAB export." },
  { target: "nav-script", title: "Script", keys: "Alt+5",
    text: "Run Python scripts with the app's connection (x2cscope). Run, Stop and the output are always visible; the code opens with Edit." },
  { target: "nav-dashboard", title: "Dashboard",
    text: "Opens the dashboard in its own window: gauges, switches, knobs, trends, scope and data logger. Writes need Read/write." },
  { target: "nav-settings", title: "Settings",
    text: "Call rate of the firmware's X2Cscope update (time axis), theme, programmer tool, password and access from other computers, help links." },
  { target: "top-session", title: "Session",
    text: "The open session (its file in the tooltip). A dot shows unsaved changes; Save (Ctrl+S) writes them, Revert loads the file again." },
  { target: "top-status", title: "Connection",
    text: "Shows the variable file and the interface while connected. Click it to go to the Connect view." },
  { target: "top-theme", title: "Light or dark", text: "Switches between the light and the dark theme." },
  { target: "top-help", title: "Actions and help", keys: "Ctrl+K",
    text: "Search all actions (connect, capture, run the script, open a session…) and short help topics. This tour is there too." },
];
