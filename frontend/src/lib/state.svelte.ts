// Shared reactive state of the frontend, fed by the backend events.

import { api } from "./api";
import { EventSocket } from "./events";
import type {
  AppInfo, DashboardState, ProgramInfo, RemoteStatus, UpdateStatus, ScopeCapture, ScopeState, ScriptState, SessionInfo, Settings, Status, StreamState,
  WatchItem, WatchRow,
} from "./types";

export interface Toast {
  id: number;
  kind: "info" | "error" | "success";
  text: string;
}

export const app = $state({
  socketOpen: false,
  info: null as AppInfo | null,
  status: null as Status | null,
  settings: { update_frequency_hz: 20000 } as Settings,
  watchList: { period_s: 0.25, items: [] as WatchItem[] },
  watchValues: {} as Record<string, WatchRow>,
  scope: null as ScopeState | null,
  capture: null as ScopeCapture | null,
  stream: null as StreamState | null,
  script: null as ScriptState | null,
  scriptOutput: "",
  dashboard: null as DashboardState | null,
  dashboardValues: {} as Record<string, any>,
  session: null as SessionInfo | null,
  remote: null as RemoteStatus | null,
  program: null as ProgramInfo | null,
  update: null as UpdateStatus | null,
  programOutput: "",
  toasts: [] as Toast[],
  narrow: false,           // phone-sized screen
});

// The Script view starts with the code hidden; the script bar's Edit opens it
export const scriptUi = $state({ editorOpen: false, open: "" });

export const valueKey = (name: string, sfr: boolean) => `${sfr ? 1 : 0}:${name}`;

let toastId = 0;
export function toast(text: string, kind: Toast["kind"] = "info", ms = 4000) {
  const id = ++toastId;
  app.toasts.push({ id, kind, text });
  setTimeout(() => {
    const index = app.toasts.findIndex((t) => t.id === id);
    if (index >= 0) app.toasts.splice(index, 1);
  }, kind === "error" ? Math.max(ms, 8000) : ms);
}

const MAX_SCRIPT_OUTPUT = 200_000;
export const socket = new EventSocket();
type BinaryListener = (data: ArrayBuffer) => void;
const binaryListeners = new Set<BinaryListener>();

export function onStreamMessage(listener: BinaryListener): () => void {
  binaryListeners.add(listener);
  return () => binaryListeners.delete(listener);
}

type Listener = (topic: string, data: any) => void;
const listeners = new Set<Listener>();
export function onEvent(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function handle(topic: string, data: any) {
  switch (topic) {
    case "status":
      app.status = data;
      if (data.settings) app.settings = data.settings;
      break;
    case "settings":
      app.settings = data;
      break;
    case "watch_list": {
      // values of variables no longer in the list are dropped (a new session, maybe another firmware)
      const keep = new Set((data.items as WatchItem[]).map((i) => valueKey(i.name, i.sfr)));
      for (const key of Object.keys(app.watchValues)) if (!keep.has(key)) delete app.watchValues[key];
      app.watchList = data;
      break;
    }
    case "watch":
      for (const row of data.values as WatchRow[]) app.watchValues[valueKey(row.name, row.sfr)] = row;
      break;
    case "scope_state":
      app.scope = data;
      break;
    case "scope":
      app.capture = data;
      break;
    case "stream_state":
      app.stream = data;
      break;
    case "script_state":
      app.script = { ...app.script, ...data };
      break;
    case "script_output":
      app.scriptOutput = ((data.replace ? "" : app.scriptOutput) + data.text).slice(-MAX_SCRIPT_OUTPUT);
      break;
    case "dashboard_state":
      app.dashboard = data;
      break;
    case "dashboard_values":
      Object.assign(app.dashboardValues, data.values);
      break;
    case "session":
      app.session = data;
      break;
    case "remote":
      app.remote = data;
      break;
    case "update":
      app.update = { ...(app.update ?? {}), ...data };
      break;
    case "program_info":
      app.program = data;
      break;
    case "program_state":
      if (app.program) app.program.state = data;
      break;
    case "program_output":
      app.programOutput = ((data.replace ? "" : app.programOutput) + data.text).slice(-MAX_SCRIPT_OUTPUT);
      break;
    case "error":
      toast(`${data.source}: ${data.message}`, "error");
      break;
  }
  for (const listener of listeners) listener(topic, data);
}

export const NARROW_QUERY = "(max-width: 760px)";

function watchNarrow() {
  const query = window.matchMedia(NARROW_QUERY);
  app.narrow = query.matches;
  query.addEventListener("change", (e) => (app.narrow = e.matches));
}

export async function startApp(topics: string[] | null = null) {
  watchNarrow();
  app.info = await api.get<AppInfo>("/api/info");
  // the version in the title of the window and the browser tab
  const page = document.title.replace(/^pyX2Cscope( [\d.]+)?/, "").trim();
  document.title = `pyX2Cscope ${app.info.version}${page ? ` ${page}` : ""}`;
  const ws = topics ? new EventSocket(topics) : socket;
  ws.on(handle);
  ws.onBinary((data) => {
    for (const listener of binaryListeners) listener(data);
  });
  ws.onOpenChange = (open) => (app.socketOpen = open);
  ws.connect();
}

export function formatValue(value: any, digits = 6): string {
  if (value === null || value === undefined) return "–";
  if (Array.isArray(value)) return `[${value.map((v) => formatValue(v, digits)).join(", ")}]`;
  if (typeof value === "number") {
    if (Number.isInteger(value)) return String(value);
    return Number(value.toPrecision(digits)).toString();
  }
  return String(value);
}

const WATCH_DECIMALS = 4;
const SMALL_VALUE = 1e-4;
const FLOAT_DIGITS = 7;        // float32 values have about 7 significant digits; beyond is conversion noise

/** Value with at most 4 decimals, trailing zeros removed (1.23456789 -> "1.2346"); values smaller than
 *  0.0001 keep 4 significant digits so they do not show as 0. Integers and texts are unchanged. */
export function formatDecimals(value: any, decimals = WATCH_DECIMALS): string {
  if (Array.isArray(value)) return `[${value.map((v) => formatDecimals(v, decimals)).join(", ")}]`;
  if (typeof value !== "number" || Number.isInteger(value) || !Number.isFinite(value)) return formatValue(value);
  // the value as written, without binary noise (123 * 0.01 = 1.2300000000000002 is 1.23): unchanged up to 4 decimals
  const clean = String(Number(value.toPrecision(FLOAT_DIGITS)));
  const fraction = clean.includes("e") ? Infinity : (clean.split(".")[1] ?? "").length;
  if (fraction <= decimals) return clean;
  if (Math.abs(value) < SMALL_VALUE) return String(Number(value.toPrecision(decimals)));
  return String(Number(value.toFixed(decimals)));
}

/** The theme chosen in this browser (Settings, top bar), else the one of the system (light or dark). */
export function theme(): "dark" | "light" {
  const chosen = localStorage.getItem("pyx2cscope-theme");
  if (chosen === "dark" || chosen === "light") return chosen;
  return matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function applyTheme(value: "dark" | "light") {
  localStorage.setItem("pyx2cscope-theme", value);
  document.documentElement.dataset.theme = value;
}
