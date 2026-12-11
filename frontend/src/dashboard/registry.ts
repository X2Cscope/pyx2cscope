// Widget types of the dashboard. One entry per type drives the "Add" palette, the settings form, the
// default size and the default settings; WidgetTile.svelte renders the body by `kind`.
// The backend (pyx2cscope/app/dashboard.py) only knows the kinds and which variables they read.

import type { Widget } from "../lib/types";

export type FieldKind = "text" | "textarea" | "number" | "bool" | "choice" | "color" | "file" | "svg" | "channels";

export interface Field {
  key: string;
  label: string;
  kind: FieldKind;
  /** Stored on the widget itself (label, unit, minimum, ...) instead of `props`. */
  own?: boolean;
  options?: [string, string][];
  placeholder?: string;
  min?: number;
  max?: number;
  step?: number | "any";
  hint?: string;
  /** Show the field only when this returns true. */
  when?: (w: Widget) => boolean;
  /** File fields: what is chosen (default: a CSV file to write). */
  fileKind?: "csv" | "script";
  /** Value when the setting is missing (older dashboards). */
  default?: any;
  /** Use the full width of the form. */
  wide?: boolean;
}

export type Binding = "one" | "many" | "none";
export type Category = "Values" | "Indicators" | "Controls" | "Plots" | "Scope" | "Data" | "Layout";

export interface WidgetType {
  kind: string;
  title: string;
  icon: string;
  category: Category;
  description: string;
  binding: Binding;
  /** Number of variables of "many" widgets. */
  minVars?: number;
  maxVars?: number;
  /** Default size in grid cells and in pixels (free layout). */
  grid: { w: number; h: number };
  free: { w: number; h: number };
  writable?: boolean;
  props?: Record<string, any>;
  fields: Field[];
}

export const CATEGORIES: Category[] = ["Values", "Indicators", "Controls", "Plots", "Scope", "Data", "Layout"];

// ---------------------------------------------------------------------- shared fields

const LABEL: Field = { key: "label", label: "Label", kind: "text", own: true, placeholder: "variable name" };
const UNIT: Field = { key: "unit", label: "Unit", kind: "text", own: true };
const MIN: Field = { key: "minimum", label: "Minimum", kind: "number", own: true, step: "any", placeholder: "type range" };
const MAX: Field = { key: "maximum", label: "Maximum", kind: "number", own: true, step: "any", placeholder: "type range" };
const DECIMALS: Field = { key: "decimals", label: "Decimals", kind: "number", min: 0, max: 8, step: 1, placeholder: "auto" };
const THRESHOLDS: Field[] = [
  { key: "warn_high", label: "Warning above", kind: "number", step: "any", placeholder: "none" },
  { key: "crit_high", label: "Critical above", kind: "number", step: "any", placeholder: "none" },
  { key: "warn_low", label: "Warning below", kind: "number", step: "any", placeholder: "none" },
  { key: "crit_low", label: "Critical below", kind: "number", step: "any", placeholder: "none" },
];
const COLORS: Field[] = [
  { key: "color", label: "Accent colour", kind: "color" },
  { key: "background", label: "Background", kind: "color" },
  { key: "text_color", label: "Text colour", kind: "color" },
];
// widgets have no background or frame unless "card" is set; title and parts can be hidden
const CARD: Field = { key: "card", label: "Background and frame", kind: "bool" };
const SHOW_TITLE: Field = { key: "show_title", label: "Show the title", kind: "bool", default: true };
const WRITE: Field[] = [
  { key: "ramp_rate", label: "Ramp rate (units/s, 0 = jump)", kind: "number", own: true, min: 0, step: "any" },
  { key: "confirm", label: "Ask before writing", kind: "bool" },
];
const DISPLAY_AS: [string, string][] = [
  ["auto", "automatic (from the type)"], ["int", "number + slider"], ["float", "number + slider (float)"], ["bool", "switch"],
  ["enum", "enum buttons"], ["bits", "bit field"], ["array", "array bars"], ["label", "value only"], ["trend", "value + trend"],
];

// ---------------------------------------------------------------------- types

export const WIDGET_TYPES: WidgetType[] = [
  {
    kind: "auto", title: "Variable", icon: "eye", category: "Values", binding: "one", writable: true,
    description: "Value with the control that fits its type: switch, enum buttons, bit field, slider or array bars.",
    grid: { w: 3, h: 2 }, free: { w: 240, h: 160 },
    props: { show_title: true, show_value: true, show_trend: false, show_slider: true, show_input: true, show_state: false },
    fields: [LABEL, { key: "kind", label: "Show as", kind: "choice", own: true, options: DISPLAY_AS }, UNIT, MIN, MAX,
      { key: "step", label: "Step", kind: "number", own: true, step: "any", placeholder: "auto" },
      { key: "writable", label: "Writable", kind: "bool", own: true }, ...WRITE,
      SHOW_TITLE,
      { key: "show_value", label: "Show the value", kind: "bool", default: true, hint: "numbers and bit fields" },
      { key: "show_trend", label: "Show the recent values (line)", kind: "bool" },
      { key: "show_slider", label: "Show the slider", kind: "bool", default: true, when: (w) => w.writable },
      { key: "show_input", label: "Show the input box", kind: "bool", default: true, when: (w) => w.writable },
      { key: "show_state", label: "Show ON / OFF next to a switch", kind: "bool" }, CARD, ...COLORS],
  },
  {
    kind: "numeric", title: "Numeric display", icon: "info", category: "Indicators", binding: "one",
    description: "Large value with unit; the colour changes at the warning and critical limits.",
    grid: { w: 3, h: 2 }, free: { w: 220, h: 120 }, props: { style: "plain", size: 36 },
    fields: [LABEL, UNIT, DECIMALS,
      { key: "style", label: "Style", kind: "choice", options: [["plain", "plain"], ["lcd", "7-segment (LCD)"]] },
      { key: "size", label: "Font size (px)", kind: "number", min: 10, max: 160, step: 1 }, ...THRESHOLDS, CARD, ...COLORS],
  },
  {
    kind: "gauge", title: "Gauge", icon: "clock", category: "Indicators", binding: "one",
    description: "Arc meter; the arc turns amber or red at the warning and critical limits.",
    grid: { w: 3, h: 3 }, free: { w: 240, h: 220 }, props: { style: "arc", ticks: 5 },
    fields: [LABEL, UNIT, MIN, MAX, DECIMALS,
      { key: "style", label: "Style", kind: "choice", options: [["arc", "270° arc"], ["semi", "semicircle"]] },
      { key: "ticks", label: "Scale marks", kind: "number", min: 0, max: 20, step: 1 },
      { key: "tick_labels", label: "Number at every mark", kind: "bool", hint: "off: only minimum and maximum" },
      ...THRESHOLDS, CARD, ...COLORS],
  },
  {
    kind: "bar", title: "Bar", icon: "grid", category: "Indicators", binding: "one",
    description: "Horizontal or vertical bar between minimum and maximum, with limit colours.",
    grid: { w: 3, h: 2 }, free: { w: 240, h: 110 }, props: { orientation: "horizontal" },
    fields: [LABEL, UNIT, MIN, MAX, DECIMALS,
      { key: "orientation", label: "Orientation", kind: "choice", options: [["horizontal", "horizontal"], ["vertical", "vertical"]] },
      ...THRESHOLDS, CARD, ...COLORS],
  },
  {
    kind: "led", title: "LED / lamp", icon: "sun", category: "Indicators", binding: "one",
    description: "Status lamp: on when the value is not zero, above a threshold or when a bit is set.",
    grid: { w: 2, h: 2 }, free: { w: 140, h: 120 }, props: { mode: "nonzero", on_color: "#3fcf8e", off_color: "" },
    fields: [LABEL,
      { key: "mode", label: "On when", kind: "choice", options: [["nonzero", "value is not 0"], ["above", "value ≥ threshold"], ["bit", "bit is set"]] },
      { key: "threshold", label: "Threshold", kind: "number", step: "any", when: (w) => w.props.mode === "above" },
      { key: "bit", label: "Bit number", kind: "number", min: 0, max: 63, step: 1, when: (w) => w.props.mode === "bit" },
      { key: "invert", label: "Invert", kind: "bool" },
      { key: "blink", label: "Blink when on", kind: "bool" },
      { key: "on_color", label: "On colour", kind: "color" },
      { key: "off_color", label: "Off colour", kind: "color" },
      { key: "on_text", label: "Text when on", kind: "text", placeholder: "ON" },
      { key: "off_text", label: "Text when off", kind: "text", placeholder: "OFF" }, CARD,
      { key: "background", label: "Background", kind: "color" }, { key: "text_color", label: "Text colour", kind: "color" }],
  },
  {
    kind: "knob", title: "Knob", icon: "refresh", category: "Controls", binding: "one", writable: true,
    description: "Rotary control: drag up/down or turn the mouse wheel; writes when released (with ramp and limits).",
    grid: { w: 2, h: 3 }, free: { w: 180, h: 200 },
    fields: [LABEL, UNIT, MIN, MAX, { key: "step", label: "Step", kind: "number", own: true, step: "any", placeholder: "auto" },
      DECIMALS, ...WRITE, CARD, ...COLORS],
  },
  {
    kind: "button", title: "Push button", icon: "play", category: "Controls", binding: "one", writable: true,
    description: "Writes a preset value, toggles between two values, or writes one value while pressed and another on release.",
    grid: { w: 2, h: 2 }, free: { w: 160, h: 100 }, props: { mode: "preset", value: 1, release: 0, text: "" },
    fields: [LABEL,
      { key: "mode", label: "Mode", kind: "choice", options: [["preset", "write a value"], ["toggle", "toggle between two values"],
        ["momentary", "momentary (press / release)"]] },
      { key: "text", label: "Button text", kind: "text", placeholder: "label" },
      { key: "value", label: "Value (press / on)", kind: "number", step: "any" },
      { key: "release", label: "Value (release / off)", kind: "number", step: "any", when: (w) => w.props.mode !== "preset" },
      { key: "confirm", label: "Ask before writing", kind: "bool" }, CARD, ...COLORS],
  },
  {
    kind: "restore", title: "Restore button", icon: "history", category: "Controls", binding: "none",
    description: "Writes back every value changed since Read/write was switched on (reset), then read only.",
    grid: { w: 2, h: 2 }, free: { w: 160, h: 90 }, props: { text: "Restore", confirm: true, show_count: true },
    fields: [{ key: "text", label: "Button text", kind: "text", placeholder: "Restore" },
      { key: "confirm", label: "Ask before restoring", kind: "bool", default: true },
      { key: "show_count", label: "Show the number of changed values", kind: "bool", default: true },
      CARD, ...COLORS],
  },
  {
    kind: "script", title: "Script button", icon: "code", category: "Controls", binding: "none",
    description: "Runs a Python script (like the Script view): Start only, or Start / Stop.",
    grid: { w: 2, h: 2 }, free: { w: 180, h: 110 }, props: { path: "", mode: "startstop", show_output: true },
    fields: [LABEL,
      { key: "path", label: "Script", kind: "file", fileKind: "script", wide: true },
      { key: "mode", label: "Buttons", kind: "choice", options: [["startstop", "Start / Stop"], ["start", "Start only"]] },
      { key: "text", label: "Start text", kind: "text", placeholder: "Start" },
      { key: "stop_text", label: "Stop text", kind: "text", placeholder: "Stop", when: (w) => w.props.mode !== "start" },
      { key: "show_output", label: "Show the last output line", kind: "bool", default: true },
      { key: "confirm", label: "Ask before starting", kind: "bool" }, CARD, ...COLORS],
  },
  {
    kind: "multitrend", title: "Trend", icon: "stream", category: "Plots", binding: "many", minVars: 1, maxVars: 8,
    description: "Several variables over time (dashboard poll rate) with a dot at the current value.",
    grid: { w: 6, h: 3 }, free: { w: 520, h: 260 }, props: { timespan_s: 30 },
    fields: [LABEL, { key: "timespan_s", label: "Time span (s)", kind: "number", min: 1, max: 3600, step: 1 },
      { key: "y_min", label: "Y minimum", kind: "number", step: "any", placeholder: "auto" },
      { key: "y_max", label: "Y maximum", kind: "number", step: "any", placeholder: "auto" }, CARD,
      { key: "background", label: "Background", kind: "color" }],
  },
  {
    kind: "xy", title: "X-Y plot", icon: "scope", category: "Plots", binding: "many", minVars: 2, maxVars: 2,
    description: "One variable against another (e.g. alpha/beta or d/q currents), with a fading trail.",
    grid: { w: 4, h: 4 }, free: { w: 320, h: 320 }, props: { trail: 300, mode: "line" },
    fields: [LABEL, { key: "mode", label: "Draw", kind: "choice", options: [["line", "line"], ["scatter", "dots"]] },
      { key: "trail", label: "Trail (points)", kind: "number", min: 2, max: 20000, step: 1 },
      { key: "x_min", label: "X minimum", kind: "number", step: "any", placeholder: "auto" },
      { key: "x_max", label: "X maximum", kind: "number", step: "any", placeholder: "auto" },
      { key: "y_min", label: "Y minimum", kind: "number", step: "any", placeholder: "auto" },
      { key: "y_max", label: "Y maximum", kind: "number", step: "any", placeholder: "auto" },
      { key: "equal", label: "Same scale on X and Y", kind: "bool" }, CARD,
      { key: "color", label: "Line colour", kind: "color" }, { key: "background", label: "Background", kind: "color" }],
  },
  {
    kind: "scope", title: "Scope plot", icon: "scope", category: "Scope", binding: "none",
    description: "The channels of the scope capture (configured in the Scope view or with the scope control widget).",
    grid: { w: 6, h: 4 }, free: { w: 560, h: 320 },
    fields: [LABEL, { key: "channels", label: "Channels", kind: "channels", wide: true, hint: "None selected: all channels" },
      CARD, { key: "background", label: "Background", kind: "color" }],
  },
  {
    kind: "scopectl", title: "Scope control", icon: "single", category: "Scope", binding: "none",
    description: "Single / Run / Stop of the scope, trigger source, level, edge and the sample factor.",
    grid: { w: 3, h: 3 }, free: { w: 280, h: 250 }, props: { show_trigger: true, show_sampling: true },
    fields: [LABEL, { key: "show_trigger", label: "Show the trigger settings", kind: "bool" },
      { key: "show_sampling", label: "Show the sample factor", kind: "bool" }, CARD, ...COLORS],
  },
  {
    kind: "logger", title: "Data logger", icon: "save", category: "Data", binding: "many", minVars: 0, maxVars: 32,
    description: "Writes variables to a CSV file at a fixed sample period (without variables: every dashboard variable).",
    grid: { w: 3, h: 2 }, free: { w: 280, h: 140 },
    props: { file: "", sample_ms: 100, mode: "new", separator: ",", decimal: "." },
    fields: [LABEL, { key: "file", label: "CSV file", kind: "file", fileKind: "csv", wide: true },
      { key: "sample_ms", label: "Sample period (ms)", kind: "number", min: 10, max: 3600000, step: 1 },
      { key: "mode", label: "File", kind: "choice", options: [["new", "new file per start (time in the name)"], ["overwrite", "overwrite"], ["append", "append"]] },
      { key: "separator", label: "Separator", kind: "choice", options: [[",", "comma"], [";", "semicolon"], ["tab", "tab"]] },
      { key: "decimal", label: "Decimal mark", kind: "choice", options: [[".", "point (1.5)"], [",", "comma (1,5): uses ; as separator"]] },
      CARD, ...COLORS],
  },
  {
    kind: "text", title: "Text", icon: "edit", category: "Layout", binding: "none",
    description: "Heading or note.", grid: { w: 4, h: 1 }, free: { w: 300, h: 50 },
    props: { text: "Text", size: 18, align: "left", bold: true },
    fields: [{ key: "text", label: "Text", kind: "textarea", wide: true },
      { key: "size", label: "Font size (px)", kind: "number", min: 8, max: 160, step: 1 },
      { key: "align", label: "Alignment", kind: "choice", options: [["left", "left"], ["center", "center"], ["right", "right"]] },
      { key: "bold", label: "Bold", kind: "bool" }, CARD,
      { key: "background", label: "Background", kind: "color" }, { key: "text_color", label: "Text colour", kind: "color" }],
  },
  {
    kind: "group", title: "Group", icon: "grid", category: "Layout", binding: "none",
    description: "Frame with a title around other widgets (placed behind them).", grid: { w: 6, h: 4 }, free: { w: 420, h: 300 },
    fields: [{ ...LABEL, placeholder: "title" }, { key: "color", label: "Frame colour", kind: "color" },
      { key: "background", label: "Background", kind: "color" }, { key: "text_color", label: "Title colour", kind: "color" }],
  },
  {
    kind: "picture", title: "SVG picture", icon: "file", category: "Layout", binding: "none",
    description: "Drawing of the board or the system, placed behind the other widgets (free layout: values on top of it).",
    grid: { w: 6, h: 4 }, free: { w: 480, h: 320 }, props: { fit: "contain", opacity: 100 },
    fields: [{ key: "svg", label: "Picture (SVG)", kind: "svg", wide: true },
      { key: "fit", label: "Fit", kind: "choice", options: [["contain", "fit"], ["cover", "fill (crop)"], ["fill", "stretch"], ["none", "original size"]] },
      { key: "opacity", label: "Opacity (%)", kind: "number", min: 0, max: 100, step: 1 }, CARD,
      { key: "background", label: "Background", kind: "color" }],
  },
];

// widgets of one variable with a unit get gain and offset (shown = raw · gain + offset), after the unit
const GAIN: Field = { key: "gain", label: "Gain", kind: "number", step: "any", placeholder: "1",
  hint: "shown = raw × gain + offset; limits, step and ramp in these units" };
const OFFSET: Field = { key: "offset", label: "Offset", kind: "number", step: "any", placeholder: "0" };
for (const type of WIDGET_TYPES) {
  const at = type.fields.indexOf(UNIT);
  if (type.binding === "one" && at >= 0) type.fields.splice(at + 1, 0, GAIN, OFFSET);
}
// controls that show their value can hide it (the "Variable" entry has the field already)
const SHOW_VALUE: Field = { key: "show_value", label: "Show the value", kind: "bool", default: true };
for (const kind of ["knob", "bar"]) {
  const type = WIDGET_TYPES.find((t) => t.kind === kind)!;
  type.fields.splice(type.fields.indexOf(UNIT), 0, SHOW_VALUE);
}

// every widget with a label can hide its title (the "Variable" entry has the field already)
for (const type of WIDGET_TYPES) {
  const at = type.fields.indexOf(LABEL);
  if (at >= 0 && !type.fields.includes(SHOW_TITLE) && !["group", "button"].includes(type.kind)) type.fields.splice(at + 1, 0, SHOW_TITLE);
}

/** Kinds that show one variable with the type-dependent control (the "Variable" entry of the palette). */
export const VALUE_KINDS = ["auto", "bool", "enum", "bits", "int", "float", "array", "label", "trend"];
/** Kinds placed behind the others. */
export const BACKGROUND_KINDS = ["group", "picture"];

const BY_KIND = new Map(WIDGET_TYPES.map((t) => [t.kind, t]));

/** Return the type of a widget; the value kinds (switch, slider, ...) share the "Variable" entry. */
export function widgetType(kind: string): WidgetType {
  return BY_KIND.get(kind) ?? BY_KIND.get(VALUE_KINDS.includes(kind) ? "auto" : "auto")!;
}

export function newId(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(4)), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** A new widget of a type at a position (grid cells or pixels). */
export function createWidget(kind: string, layout: "grid" | "free", at: { x: number; y: number },
  binding: { name?: string; sfr?: boolean; vars?: { name: string; sfr: boolean }[] } = {}): Widget {
  const type = widgetType(kind);
  const size = layout === "grid" ? type.grid : type.free;
  return {
    id: newId(), kind, name: binding.name ?? "", sfr: binding.sfr ?? false, label: "", unit: "",
    x: at.x, y: at.y, w: size.w, h: size.h, minimum: null, maximum: null, step: null, ramp_rate: 0,
    writable: type.writable ?? false,
    vars: (binding.vars ?? []).map((v) => ({ name: v.name, sfr: v.sfr, label: "", color: "" })),
    props: structuredClone(type.props ?? {}),
  };
}

// ---------------------------------------------------------------------- shared helpers of the widgets

export type Level = "normal" | "warn" | "crit";

function limit(v: unknown): number | null {
  return v === "" || v === null || v === undefined || Number.isNaN(Number(v)) ? null : Number(v);
}

/** Alarm level of a value from the widget's warning and critical limits (high and low side). */
export function level(value: unknown, props: Record<string, any>): Level {
  if (typeof value !== "number") return "normal";
  const ch = limit(props.crit_high), cl = limit(props.crit_low), wh = limit(props.warn_high), wl = limit(props.warn_low);
  if ((ch !== null && value >= ch) || (cl !== null && value <= cl)) return "crit";
  if ((wh !== null && value >= wh) || (wl !== null && value <= wl)) return "warn";
  return "normal";
}

export function levelColor(lvl: Level, normal = "var(--accent)"): string {
  return lvl === "crit" ? "var(--err)" : lvl === "warn" ? "var(--warn)" : normal;
}

/** Format with fixed decimals, or 5 significant digits when `decimals` is not set. */
export function formatNumber(value: unknown, decimals: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return value === null || value === undefined ? "–" : String(value);
  const d = limit(decimals);
  if (d !== null) return value.toFixed(Math.max(0, Math.min(8, d)));
  if (Number.isInteger(value)) return String(value);
  return String(+value.toPrecision(5));
}

/** "Nice" tick values between min and max (steps of 1, 2, 2.5, 5 x 10^n). */
export function niceTicks(min: number, max: number, count: number): number[] {
  if (!(max > min) || count < 1) return [];
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-9; v += step) ticks.push(+v.toPrecision(12));
  return ticks;
}

export function propNumber(props: Record<string, any>, key: string): number | null {
  return limit(props[key]);
}
