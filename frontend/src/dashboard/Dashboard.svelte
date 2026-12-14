<script lang="ts">
  // Dashboard: its own page (/dashboard) on the same backend. Two layouts: a 12-column grid (also for
  // phones) or a free canvas in pixels (widgets on top of an SVG picture). Edit mode: add widgets from
  // the palette, select (click, Ctrl+click, drag a frame), move, resize, align, undo, copy and paste.
  // Run mode is fixed and touch-friendly. Writes need Read/write (the default; Read only shows values only).
  import { onMount } from "svelte";
  import FileBrowser from "../components/FileBrowser.svelte";
  import Icon from "../components/Icon.svelte";
  import Modal from "../components/Modal.svelte";
  import Toasts from "../components/Toasts.svelte";
  import VariablePicker from "../components/VariablePicker.svelte";
  import { api, errorText } from "../lib/api";
  import { basename, dirname, pickFile } from "../lib/files.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { app, applyTheme, onEvent, startApp, theme, toast } from "../lib/state.svelte";
  import type { DashboardCanvas, Widget } from "../lib/types";
  import { addValues } from "./history.svelte";
  import { BACKGROUND_KINDS, CATEGORIES, createWidget, newId, WIDGET_TYPES, type WidgetType, widgetType } from "./registry";
  import WidgetSettings from "./WidgetSettings.svelte";
  import WidgetTile from "./WidgetTile.svelte";
  import { changedCount, restoreValues } from "./restore";

  const COLUMNS = 12;
  const ROW_PX = 84;
  const GAP_PX = 10;
  const PAD_PX = 16;
  const DRAG_THRESHOLD_PX = 3;
  const UNDO_LIMIT = 100;
  const COALESCE_MS = 1200;
  const CLIPBOARD_KEY = "pyx2cscope-dashboard-clipboard";
  const MIN_FREE_PX = 24;

  type Layout = "grid" | "free";
  interface Snapshot { widgets: Widget[]; layout: Layout; canvas: DashboardCanvas; poll_s: number }

  let editing = $state(false);
  let currentTheme = $state(theme());
  let widgets = $state<Widget[]>([]);
  let mode = $state<Layout>("grid");
  let canvas = $state<DashboardCanvas>({ width: 1280, height: 800, snap: 10 });
  let pollS = $state(0.1);
  let synced = "";
  let selected = $state<string[]>([]);
  let primary = $state<string | null>(null);
  let settingsFor = $state<Widget | null>(null);
  let paletteOpen = $state(false);
  let layoutOpen = $state(false);
  let area: HTMLDivElement | undefined = $state();
  let areaWidth = $state(1200);
  let band = $state<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  let dashboardFile = $state(localStorage.getItem("pyx2cscope-dashboard-file") ?? "");

  // ---------------------------------------------------------------- backend sync

  onMount(() => {
    startApp(["status", "settings", "dashboard_state", "dashboard_values", "scope_state", "scope", "script_state", "script_output", "error", "session"])
      .catch((e) => toast(errorText(e), "error"));
    api.get("/api/dashboard/file").then((r) => { if (r.path) dashboardFile = r.path; }).catch(() => {});
    return onEvent((topic, data) => {
      if (topic === "dashboard_values") addValues(data.time, data.values);
    });
  });

  $effect(() => {
    const d = app.dashboard;
    if (!d) return;
    const key = JSON.stringify([d.widgets, d.layout, d.canvas, d.poll_s]);
    if (key !== synced && !drag) {
      synced = key;
      widgets = JSON.parse(JSON.stringify(d.widgets));
      mode = d.layout ?? "grid";
      canvas = { ...(d.canvas ?? canvas) };
      pollS = d.poll_s;
      selected = selected.filter((id) => widgets.some((w) => w.id === id));
      if (!widgets.length && !editing) editing = true;
    }
  });

  function snapshot(): Snapshot {
    return JSON.parse(JSON.stringify({ widgets: $state.snapshot(widgets), layout: mode, canvas: $state.snapshot(canvas), poll_s: pollS }));
  }

  async function save() {
    const s = snapshot();
    synced = JSON.stringify([s.widgets, s.layout, s.canvas, s.poll_s]);
    try {
      await api.put("/api/dashboard", s);
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // ---------------------------------------------------------------- undo / redo

  let undoStack = $state<Snapshot[]>([]);
  let redoStack = $state<Snapshot[]>([]);
  let lastKey = "";
  let lastTime = 0;

  /** Remember the state before a change; repeated changes with the same key are one undo step. */
  function commit(key = "") {
    const now = Date.now();
    if (key && key === lastKey && now - lastTime < COALESCE_MS) {
      lastTime = now;
      return;
    }
    lastKey = key;
    lastTime = now;
    undoStack = [...undoStack.slice(-UNDO_LIMIT + 1), snapshot()];
    redoStack = [];
  }

  function apply(s: Snapshot) {
    widgets = s.widgets;
    mode = s.layout;
    canvas = s.canvas;
    pollS = s.poll_s;
    selected = selected.filter((id) => widgets.some((w) => w.id === id));
    save();
  }

  function undo() {
    const s = undoStack.at(-1);
    if (!s) return;
    redoStack = [...redoStack, snapshot()];
    undoStack = undoStack.slice(0, -1);
    lastKey = "";
    apply(s);
  }

  function redo() {
    const s = redoStack.at(-1);
    if (!s) return;
    undoStack = [...undoStack, snapshot()];
    redoStack = redoStack.slice(0, -1);
    lastKey = "";
    apply(s);
  }

  // ---------------------------------------------------------------- geometry

  const scale = $derived(mode === "free" ? Math.min(1, Math.max(0.2, (areaWidth - 2 * PAD_PX) / canvas.width)) : 1);

  function cell() {
    const width = (area?.clientWidth ?? 1200) - 2 * PAD_PX;
    return { w: (width - GAP_PX * (COLUMNS - 1)) / COLUMNS + GAP_PX, h: ROW_PX + GAP_PX };
  }

  function clamp(w: Widget) {
    if (mode === "grid") {
      w.w = Math.max(1, Math.min(COLUMNS, Math.round(w.w)));
      w.h = Math.max(1, Math.round(w.h));
      w.x = Math.max(0, Math.min(COLUMNS - w.w, Math.round(w.x)));
      w.y = Math.max(0, Math.round(w.y));
    } else {
      w.w = Math.max(MIN_FREE_PX, Math.min(canvas.width, Math.round(w.w)));
      w.h = Math.max(MIN_FREE_PX, Math.min(canvas.height, Math.round(w.h)));
      w.x = Math.max(0, Math.min(canvas.width - w.w, Math.round(w.x)));
      w.y = Math.max(0, Math.min(canvas.height - w.h, Math.round(w.y)));
    }
  }

  function snapValue(v: number, alt: boolean) {
    const s = mode === "free" && !alt ? Math.max(1, canvas.snap) : 1;
    return Math.round(v / s) * s;
  }

  function freeSpot(w: number, h: number): { x: number; y: number } {
    if (mode === "free") {
      const n = widgets.length % 12;
      return { x: Math.min(canvas.width - w, 20 + n * 24), y: Math.min(canvas.height - h, 20 + n * 24) };
    }
    const solid = widgets.filter((o) => !BACKGROUND_KINDS.includes(o.kind));
    for (let y = 0; y < 400; y++) {
      for (let x = 0; x + w <= COLUMNS; x++) {
        if (!solid.some((o) => x < o.x + o.w && x + w > o.x && y < o.y + o.h && y + h > o.y)) return { x, y };
      }
    }
    return { x: 0, y: 0 };
  }

  // ---------------------------------------------------------------- selection, drag and resize

  let drag: { mode: "move" | "resize"; startX: number; startY: number; moved: boolean; origins: Map<string, Widget>; id: string } | null = null;

  function select(id: string, additive: boolean) {
    if (additive) {
      selected = selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id];
    } else if (!selected.includes(id)) {
      selected = [id];
    }
    primary = selected.includes(id) ? id : selected.at(-1) ?? null;
  }

  function pointerdown(event: PointerEvent, widget: Widget, what: "move" | "resize") {
    if (!editing || app.narrow || event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (what === "move" && target.closest("button, input, select, textarea, label")) return;
    const additive = event.ctrlKey || event.metaKey || event.shiftKey;
    if (what === "resize") {
      selected = selected.includes(widget.id) ? selected : [widget.id];
      primary = widget.id;
    } else {
      select(widget.id, additive);
      if (additive && !selected.includes(widget.id)) return;
    }
    const ids = what === "resize" ? [widget.id] : selected;
    drag = { mode: what, startX: event.clientX, startY: event.clientY, moved: false, id: widget.id,
      origins: new Map(widgets.filter((w) => ids.includes(w.id)).map((w) => [w.id, { ...w }])) };
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    event.preventDefault();
    event.stopPropagation();
  }

  function pointermove(event: PointerEvent) {
    if (band) {
      band = { ...band, x1: event.clientX, y1: event.clientY };
      return;
    }
    if (!drag) return;
    const dxPx = event.clientX - drag.startX;
    const dyPx = event.clientY - drag.startY;
    if (!drag.moved) {
      if (Math.hypot(dxPx, dyPx) < DRAG_THRESHOLD_PX) return;
      drag.moved = true;
      commit();
    }
    const c = cell();
    const dx = mode === "grid" ? Math.round(dxPx / c.w) : dxPx / scale;
    const dy = mode === "grid" ? Math.round(dyPx / c.h) : dyPx / scale;
    for (const w of widgets) {
      const o = drag.origins.get(w.id);
      if (!o) continue;
      if (drag.mode === "move") {
        w.x = mode === "grid" ? o.x + dx : snapValue(o.x + dx, event.altKey);
        w.y = mode === "grid" ? o.y + dy : snapValue(o.y + dy, event.altKey);
      } else {
        w.w = mode === "grid" ? Math.max(1, o.w + dx) : snapValue(o.w + dx, event.altKey);
        w.h = mode === "grid" ? Math.max(1, o.h + dy) : snapValue(o.h + dy, event.altKey);
      }
      clamp(w);
    }
  }

  function pointerup() {
    if (band) {
      finishBand();
      return;
    }
    if (!drag) return;
    const moved = drag.moved;
    drag = null;
    if (moved) save();
  }

  function backgroundDown(event: PointerEvent) {
    if (!editing || app.narrow || event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (target !== event.currentTarget && !target.classList.contains("free") && !target.classList.contains("grid")) return;
    if (!(event.ctrlKey || event.metaKey || event.shiftKey)) selected = [];
    band = { x0: event.clientX, y0: event.clientY, x1: event.clientX, y1: event.clientY };
  }

  function finishBand() {
    const b = band!;
    band = null;
    const left = Math.min(b.x0, b.x1), right = Math.max(b.x0, b.x1), top = Math.min(b.y0, b.y1), bottom = Math.max(b.y0, b.y1);
    if (right - left < DRAG_THRESHOLD_PX && bottom - top < DRAG_THRESHOLD_PX) return;
    const hit: string[] = [];
    for (const el of area?.querySelectorAll<HTMLElement>("[data-widget]") ?? []) {
      const r = el.getBoundingClientRect();
      if (r.left < right && r.right > left && r.top < bottom && r.bottom > top) hit.push(el.dataset.widget!);
    }
    selected = [...new Set([...selected, ...hit])];
    primary = selected.at(-1) ?? null;
  }

  const bandStyle = $derived.by(() => {
    if (!band || !area) return null;
    const r = area.getBoundingClientRect();
    return { left: Math.min(band.x0, band.x1) - r.left + area.scrollLeft, top: Math.min(band.y0, band.y1) - r.top + area.scrollTop,
      width: Math.abs(band.x1 - band.x0), height: Math.abs(band.y1 - band.y0) };
  });

  // ---------------------------------------------------------------- adding, removing, settings

  async function addType(type: WidgetType) {
    paletteOpen = false;
    const added: Widget[] = [];
    const make = (binding: Parameters<typeof createWidget>[3]) => {
      const size = mode === "grid" ? type.grid : type.free;
      const w = createWidget(type.kind, mode, freeSpot(size.w, size.h), binding);
      if (BACKGROUND_KINDS.includes(w.kind)) widgets = [w, ...widgets];
      else widgets = [...widgets, w];
      added.push(w);
    };
    if (type.binding === "one") {
      const picked = await pickVariables({ title: `${type.title}: choose variables (one widget each)`, multiple: true });
      if (!picked.length) return;
      commit();
      for (const p of picked) make({ name: p.name, sfr: p.sfr });
    } else if (type.binding === "many" && (type.minVars ?? 0) > 0) {
      const picked = await pickVariables({ title: `${type.title}: choose ${type.kind === "xy" ? "X, then Y" : "the variables"}`,
        multiple: true, max: type.maxVars });
      if (picked.length < (type.minVars ?? 0)) return picked.length ? toast(`${type.title} needs ${type.minVars} variables`, "error") : undefined;
      commit();
      make({ vars: picked });
    } else {
      commit();
      make({});
    }
    selected = added.map((w) => w.id);
    primary = selected.at(-1) ?? null;
    await save();
    if (added.length === 1 && ["text", "picture", "logger", "scope", "group", "script"].includes(type.kind)) settingsFor = added[0];
  }

  function removeSelected(ids = selected) {
    if (!ids.length) return;
    commit();
    widgets = widgets.filter((w) => !ids.includes(w.id));
    selected = selected.filter((id) => !ids.includes(id));
    save();
  }

  function openSettings(widget: Widget) {
    if (!selected.includes(widget.id)) selected = [widget.id];
    primary = widget.id;
    settingsFor = widget;
  }

  const sameKindSelected = $derived(settingsFor
    ? widgets.filter((w) => w.id !== settingsFor!.id && selected.includes(w.id) && widgetType(w.kind) === widgetType(settingsFor!.kind)).length
    : 0);

  function saveSettings(updated: Widget, changed: string[], all: boolean) {
    commit();
    widgets = widgets.map((w) => {
      if (w.id === updated.id) return { ...updated, x: w.x, y: w.y, w: w.w, h: w.h };
      if (!all || !selected.includes(w.id) || widgetType(w.kind) !== widgetType(updated.kind)) return w;
      const copy: Widget = JSON.parse(JSON.stringify(w));
      for (const key of changed) {
        if (key.startsWith("props.")) copy.props[key.slice(6)] = updated.props[key.slice(6)];
        else if (key !== "label") (copy as any)[key] = (updated as any)[key];
      }
      return copy;
    });
    settingsFor = null;
    save();
  }

  // ---------------------------------------------------------------- align, distribute, size, order

  const selection = $derived(widgets.filter((w) => selected.includes(w.id)));
  const reference = $derived(selection.find((w) => w.id === primary) ?? selection[0]);

  function arrange(fn: (list: Widget[], ref: Widget) => void) {
    if (selection.length < 2 || !reference) return;
    commit();
    const list = widgets.filter((w) => selected.includes(w.id));
    fn(list, widgets.find((w) => w.id === reference.id)!);
    list.forEach(clamp);
    save();
  }

  const half = (v: number) => (mode === "grid" ? Math.round(v / 2) : v / 2);
  const align = {
    left: () => arrange((l, r) => l.forEach((w) => (w.x = r.x))),
    center: () => arrange((l, r) => l.forEach((w) => (w.x = r.x + half(r.w - w.w)))),
    right: () => arrange((l, r) => l.forEach((w) => (w.x = r.x + r.w - w.w))),
    top: () => arrange((l, r) => l.forEach((w) => (w.y = r.y))),
    middle: () => arrange((l, r) => l.forEach((w) => (w.y = r.y + half(r.h - w.h)))),
    bottom: () => arrange((l, r) => l.forEach((w) => (w.y = r.y + r.h - w.h))),
    width: () => arrange((l, r) => l.forEach((w) => (w.w = r.w))),
    height: () => arrange((l, r) => l.forEach((w) => (w.h = r.h))),
  };

  function distribute(axis: "x" | "y") {
    if (selection.length < 3) return toast("Select at least three widgets", "error");
    arrange((list) => {
      const size = axis === "x" ? "w" : "h";
      const sorted = [...list].sort((a, b) => a[axis] - b[axis]);
      const first = sorted[0];
      const last = sorted.at(-1)!;
      const total = sorted.reduce((s, w) => s + w[size], 0);
      const gap = (last[axis] + last[size] - first[axis] - total) / (sorted.length - 1);
      let pos = first[axis];
      for (const w of sorted) {
        w[axis] = mode === "grid" ? Math.round(pos) : pos;
        pos += w[size] + gap;
      }
    });
  }

  function order(front: boolean) {
    if (!selected.length) return;
    commit();
    const picked = widgets.filter((w) => selected.includes(w.id));
    const rest = widgets.filter((w) => !selected.includes(w.id));
    widgets = front ? [...rest, ...picked] : [...picked, ...rest];
    save();
  }

  function nudge(dx: number, dy: number, resize: boolean) {
    if (!selected.length) return;
    commit(`nudge:${resize}`);
    for (const w of widgets) {
      if (!selected.includes(w.id)) continue;
      if (resize) {
        w.w += dx;
        w.h += dy;
      } else {
        w.x += dx;
        w.y += dy;
      }
      clamp(w);
    }
    save();
  }

  // ---------------------------------------------------------------- clipboard

  function copy(cut = false) {
    if (!selected.length) return;
    localStorage.setItem(CLIPBOARD_KEY, JSON.stringify({ layout: mode, canvas: $state.snapshot(canvas), widgets: $state.snapshot(selection) }));
    if (cut) removeSelected();
    else toast(`Copied ${selected.length} widget${selected.length === 1 ? "" : "s"}`, "info", 1500);
  }

  function paste(source = localStorage.getItem(CLIPBOARD_KEY)) {
    if (!source) return;
    let data: { layout: Layout; canvas: DashboardCanvas; widgets: Widget[] };
    try {
      data = JSON.parse(source);
    } catch {
      return;
    }
    if (!Array.isArray(data.widgets) || !data.widgets.length) return;
    commit();
    const offset = mode === "grid" ? 1 : Math.max(canvas.snap * 2, 20);
    const pasted = data.widgets.map((w) => {
      const copy: Widget = { ...JSON.parse(JSON.stringify(w)), id: newId() };
      if (data.layout !== mode) convert(copy, data.layout, data.canvas ?? canvas);
      copy.x += offset;
      copy.y += offset;
      clamp(copy);
      return copy;
    });
    widgets = [...widgets, ...pasted];
    selected = pasted.map((w) => w.id);
    primary = selected.at(-1) ?? null;
    save();
  }

  function duplicate() {
    if (!selected.length) return;
    paste(JSON.stringify({ layout: mode, canvas: $state.snapshot(canvas), widgets: $state.snapshot(selection) }));
  }

  // ---------------------------------------------------------------- layout mode

  function convert(w: Widget, from: Layout, fromCanvas: DashboardCanvas) {
    const cw = fromCanvas.width / COLUMNS;
    const ch = ROW_PX + GAP_PX;
    if (from === "grid") {
      [w.x, w.y, w.w, w.h] = [w.x * cw, w.y * ch, w.w * cw - GAP_PX, w.h * ch - GAP_PX];
    } else {
      [w.x, w.y, w.w, w.h] = [w.x / cw, w.y / ch, Math.max(1, (w.w + GAP_PX) / cw), Math.max(1, (w.h + GAP_PX) / ch)];
    }
  }

  function setMode(next: Layout) {
    if (next === mode) return;
    commit();
    const from = mode;
    mode = next;
    for (const w of widgets) {
      convert(w, from, canvas);
      clamp(w);
    }
    save();
  }

  function setCanvas(key: keyof DashboardCanvas, value: number) {
    if (!(value > 0)) return;
    commit(`canvas.${key}`);
    canvas[key] = Math.round(value);
    if (mode === "free") widgets.forEach(clamp);
    save();
  }

  function setPoll(ms: number) {
    if (!(ms >= 20)) return;
    commit("poll");
    pollS = ms / 1000;
    save();
  }

  // ---------------------------------------------------------------- keyboard

  function keydown(event: KeyboardEvent) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && !settingsFor) {
      event.preventDefault();          // Ctrl+S saves the dashboard, in Run and in Edit
      saveDashboard();
      return;
    }
    if (!editing || settingsFor || paletteOpen || layoutOpen) return;
    const el = event.target as HTMLElement;
    if (el.closest("input, textarea, select, [contenteditable]")) return;
    const ctrl = event.ctrlKey || event.metaKey;
    const k = event.key.toLowerCase();
    const step = mode === "grid" ? 1 : event.shiftKey ? Math.max(1, canvas.snap) : 1;
    const arrows: Record<string, [number, number]> = { arrowleft: [-step, 0], arrowright: [step, 0], arrowup: [0, -step], arrowdown: [0, step] };
    if (arrows[k]) {
      event.preventDefault();
      nudge(...arrows[k], ctrl);
    } else if (ctrl && k === "z" && !event.shiftKey) {
      event.preventDefault();
      undo();
    } else if (ctrl && (k === "y" || (k === "z" && event.shiftKey))) {
      event.preventDefault();
      redo();
    } else if (ctrl && k === "c") copy();
    else if (ctrl && k === "x") copy(true);
    else if (ctrl && k === "v") paste();
    else if (ctrl && k === "d") {
      event.preventDefault();
      duplicate();
    } else if (ctrl && k === "a") {
      event.preventDefault();
      selected = widgets.map((w) => w.id);
    } else if (k === "delete" || k === "backspace") {
      event.preventDefault();
      removeSelected();
    } else if (k === "escape") selected = [];
  }

  // ---------------------------------------------------------------- header actions

  /** Read only (no writes) or Read/write; the backend calls these states disarmed and armed. */
  async function setWritable(on: boolean) {
    if (on === !!app.dashboard?.armed) return;
    await api.post(on ? "/api/dashboard/arm" : "/api/dashboard/disarm").catch((e) => toast(errorText(e), "error"));
  }

  async function connect() {
    try {
      await api.post("/api/connect", app.status?.params);
      toast("Connected", "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  function remember(path: string) {
    dashboardFile = path;
    localStorage.setItem("pyx2cscope-dashboard-file", path);
  }

  async function openDashboard() {
    const path = await pickFile("open", "dashboard", { title: "Open a dashboard", directory: dirname(dashboardFile) });
    if (!path) return;
    try {
      commit();
      const result = await api.post("/api/dashboard/open", { path, connect: !app.status?.connected });
      remember(path);
      toast(result.error ? `Dashboard loaded, connection failed: ${result.error}` : `Dashboard ${basename(path)} loaded`,
        result.error ? "error" : "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // the file of the dashboard (opened or saved in this run); Save writes there, Save as asks
  const fileName = $derived(app.dashboard?.file ? basename(app.dashboard.file).replace(/\.x2cd\.json$|\.json$/i, "") : "");
  const fileModified = $derived(!!app.dashboard?.file_modified);

  async function saveDashboard(as = false) {
    let path = as ? null : app.dashboard?.file || null;
    if (!path) {
      const name = basename(app.dashboard?.file || dashboardFile) || `${app.status?.session_name || "dashboard"}.x2cd.json`;
      path = await pickFile("save", "dashboard", { title: "Save the dashboard", filename: name,
        directory: dirname(app.dashboard?.file || dashboardFile || app.status?.params.elf_file || "") });
    }
    if (!path) return;
    try {
      const result = await api.post("/api/dashboard/save", { path });
      remember(result.path);
      toast(`Saved ${basename(result.path)}. Start it with: pyx2cscope --dashboard "${basename(result.path)}"`, "success", 6000);
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function revertDashboard() {
    if (!confirm(`Revert ${fileName}?\n\nThe changes since it was opened or saved are discarded and it is loaded from its file again.`)) return;
    try {
      commit();
      await api.post("/api/dashboard/revert");
      toast(`${fileName} loaded from its file again`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  function toggleTheme() {
    currentTheme = currentTheme === "dark" ? "light" : "dark";
    applyTheme(currentTheme);
  }

  // ---------------------------------------------------------------- fullscreen (run mode, only the widgets)

  const CONTROLS_HIDE_MS = 2500;
  let fullscreen = $state(false);
  let controlsVisible = $state(false);
  let hideTimer: ReturnType<typeof setTimeout> | undefined;

  /** Fullscreen of the desktop window (pywebview), else of the browser page; without either, the header is hidden. */
  async function setFullscreen(on: boolean) {
    if (on === fullscreen) return;
    const pywebview = (window as any).pywebview;
    if (pywebview?.api?.toggle_fullscreen) {
      await pywebview.api.toggle_fullscreen();
    } else if (on && document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen().catch(() => {});   // e.g. iPhone: header hidden only
    } else if (!on && document.fullscreenElement) {
      await document.exitFullscreen().catch(() => {});
    }
    fullscreen = on;
    if (on) {
      editing = false;
      selected = [];
      showControls();
    }
  }

  function showControls() {
    controlsVisible = true;
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => (controlsVisible = false), CONTROLS_HIDE_MS);
  }

  onMount(() => {
    // the browser leaves fullscreen with Esc or F11 by itself
    const changed = () => { if (!document.fullscreenElement && fullscreen && !(window as any).pywebview?.api?.toggle_fullscreen) fullscreen = false; };
    const key = (e: KeyboardEvent) => {
      if (fullscreen && e.key === "Escape") setFullscreen(false);
      else if (e.key === "F11" && !editing) { e.preventDefault(); setFullscreen(!fullscreen); }
    };
    document.addEventListener("fullscreenchange", changed);
    window.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("fullscreenchange", changed);
      window.removeEventListener("keydown", key);
      clearTimeout(hideTimer);
    };
  });

  // on phones (grid layout): one column, in reading order of the desktop layout
  const phoneOrder = $derived([...widgets].sort((a, b) => a.y - b.y || a.x - b.x));
  const rows = $derived(Math.max(4, ...widgets.map((w) => w.y + w.h)));
  const armed = $derived(!!app.dashboard?.armed);
  const connected = $derived(!!app.status?.connected);
</script>

<svelte:window onpointermove={pointermove} onpointerup={pointerup} onkeydown={keydown} />

{#snippet accessSwitch(small: boolean)}
  <!-- Read only: the dashboard only shows values; Read/write: switches, sliders, knobs, buttons and scripts can write -->
  <div class="segmented access" class:small role="radiogroup" aria-label="Dashboard access">
    <button class="ro" class:on={!armed} onclick={() => setWritable(false)} disabled={!connected} role="radio" aria-checked={!armed}
      title="Read only: the dashboard only shows values, nothing is written to the target">
      <Icon name="eye" size={small ? 15 : 17} />{#if !small}<span>Read only</span>{/if}</button>
    <button class="rw" class:on={armed} onclick={() => setWritable(true)} disabled={!connected} role="radio" aria-checked={armed}
      title="Read/write: switches, sliders, knobs, buttons and script buttons can change the target (within the widget limits)">
      <Icon name="sliders" size={small ? 15 : 17} />{#if !small}<span>Read/write</span>{/if}</button>
  </div>
{/snippet}

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="page" class:readonly={connected && !armed} class:fullscreen onpointermove={() => fullscreen && showControls()}>
  {#if fullscreen}
    <!-- appears when the mouse moves or the screen is touched; Esc also leaves fullscreen -->
    <div class="fsbar row" class:visible={controlsVisible} onpointerenter={() => clearTimeout(hideTimer)}
      onpointerleave={showControls}>
      <span class="badge" class:ok={connected}><span class="dot"></span>{connected ? "connected" : "not connected"}</span>
      {@render accessSwitch(true)}
      <button class="small" onclick={() => setFullscreen(false)} title="Leave fullscreen (Esc)"><Icon name="x" size={14} /> Exit fullscreen</button>
    </div>
  {/if}
  <header class="bar row" class:hidden={fullscreen}>
    <img src="/logo.png" width="32" height="32" alt="pyX2Cscope" />
    <h2>Dashboard</h2>
    <!-- as in the main window: name (file in the tooltip), a dot while it differs from its file, Save and Revert -->
    <span class="file" title={app.dashboard?.file || "not saved to a file yet (the session keeps it)"}>{fileName || "Untitled dashboard"}</span>
    {#if fileModified}<span class="modified" title="Changed since it was opened or saved">●</span>{/if}
    <button class="ghost icon filebtn" onclick={() => saveDashboard()} disabled={!!app.dashboard?.file && !fileModified}
      title={app.dashboard?.file ? "Save the dashboard (Ctrl+S)" : "Save the dashboard to a file"}><Icon name="save" size={19} /></button>
    {#if app.dashboard?.file}
      <button class="ghost icon filebtn" onclick={revertDashboard} disabled={!fileModified}
        title="Revert: load the dashboard from its file again (discards the changes)"><Icon name="undo" size={19} /></button>
    {/if}
    <span class="grow"></span>
    {#if !app.socketOpen}<span class="badge err"><span class="dot"></span>backend not reachable</span>{/if}
    {#if connected}
      <span class="badge ok"><span class="dot"></span>connected</span>
    {:else if app.status?.params.elf_file}
      <button onclick={connect} title="Connect with {basename(app.status.params.elf_file)}"><Icon name="plug" /> Connect</button>
    {:else}
      <span class="badge"><span class="dot"></span>not connected</span>
    {/if}
    {@render accessSwitch(false)}
    <!-- write back the values changed since Read/write was switched on (count in the badge) -->
    <button class="ghost icon restorebtn" onclick={() => restoreValues()} disabled={!changedCount()}
      title={changedCount() ? `Restore: write back the ${changedCount()} value${changedCount() === 1 ? "" : "s"} changed since Read/write was switched on` : "Restore: nothing changed since Read/write was switched on"}>
      <Icon name="history" size={19} />{#if changedCount()}<span class="count">{changedCount()}</span>{/if}</button>
    {#if !editing && widgets.length}
      <button class="ghost icon" onclick={() => setFullscreen(true)} title="Fullscreen: only the widgets (F11; Esc leaves it)">
        <Icon name="fullscreen" /></button>
    {/if}
    <!-- run (fixed, touch-friendly) or edit the layout -->
    <div class="segmented modes" role="radiogroup" aria-label="Mode">
      <button class:on={!editing} onclick={() => { editing = false; selected = []; }} role="radio" aria-checked={!editing}
        title="Run: use the widgets"><Icon name="play" size={17} /></button>
      <button class:on={editing} onclick={() => (editing = true)} role="radio" aria-checked={editing}
        title="Edit the layout: add, move, resize and set up widgets"><Icon name="edit" size={17} /></button>
    </div>
    {#if editing}
      <button class="primary" onclick={() => (paletteOpen = true)}><Icon name="plus" /> Add</button>
      <button onclick={openDashboard} title="Open a dashboard file"><Icon name="folder" /> Open</button>
      <button onclick={() => saveDashboard(true)} title="Save the dashboard to another file">Save as…</button>
      <button class="ghost icon" onclick={() => (layoutOpen = true)} title="Layout: grid or free canvas, canvas size, poll rate"><Icon name="gear" /></button>
    {/if}
    <button class="ghost icon" onclick={toggleTheme} title="Light / dark"><Icon name={currentTheme === "dark" ? "sun" : "moon"} /></button>
  </header>

  {#if editing && !app.narrow}
    <div class="tools row">
      <button class="ghost small" onclick={undo} disabled={!undoStack.length} title="Undo (Ctrl+Z)"><Icon name="undo" size={14} /> Undo</button>
      <button class="ghost small" onclick={redo} disabled={!redoStack.length} title="Redo (Ctrl+Y)">Redo</button>
      <span class="sep"></span>
      <span class="dim small">{selected.length ? `${selected.length} selected` : "Click, Ctrl+click or drag a frame to select"}</span>
      {#if selected.length}
        <span class="sep"></span>
        <button class="ghost small" onclick={() => copy()} title="Copy (Ctrl+C)">Copy</button>
        <button class="ghost small" onclick={() => paste()} title="Paste (Ctrl+V)">Paste</button>
        <button class="ghost small" onclick={duplicate} title="Duplicate (Ctrl+D)">Duplicate</button>
        <button class="ghost small" onclick={() => order(true)} title="Bring to front">Front</button>
        <button class="ghost small" onclick={() => order(false)} title="Send to back">Back</button>
        <button class="ghost small danger" onclick={() => removeSelected()} title="Delete (Del)"><Icon name="trash" size={13} /></button>
      {/if}
      {#if selected.length > 1}
        <span class="sep"></span>
        <span class="dim small">Align to the last clicked:</span>
        <button class="ghost small" onclick={align.left} title="Align left">⇤</button>
        <button class="ghost small" onclick={align.center} title="Center horizontally">↔</button>
        <button class="ghost small" onclick={align.right} title="Align right">⇥</button>
        <button class="ghost small" onclick={align.top} title="Align top">⤒</button>
        <button class="ghost small" onclick={align.middle} title="Center vertically">↕</button>
        <button class="ghost small" onclick={align.bottom} title="Align bottom">⤓</button>
        <button class="ghost small" onclick={() => distribute("x")} title="Distribute horizontally (3 or more)">|||</button>
        <button class="ghost small" onclick={() => distribute("y")} title="Distribute vertically (3 or more)">☰</button>
        <button class="ghost small" onclick={align.width} title="Same width">W=</button>
        <button class="ghost small" onclick={align.height} title="Same height">H=</button>
      {/if}
      <span class="grow"></span>
      <span class="dim small">{mode === "grid" ? "Grid layout" : `Free canvas ${canvas.width}×${canvas.height}${scale < 1 ? ` · ${Math.round(scale * 100)} %` : ""}`}</span>
    </div>
  {/if}

  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="area" bind:this={area} bind:clientWidth={areaWidth} onpointerdown={backgroundDown}>
    {#if !widgets.length}
      <div class="empty">
        <Icon name="grid" size={36} />
        <div>The dashboard is empty.</div>
        <div>Press <b>Add</b> to place widgets: values, gauges, LEDs, buttons, knobs, trends, the scope, a data logger, text and pictures.</div>
        <button class="primary" onclick={() => (paletteOpen = true)}><Icon name="plus" /> Add widgets</button>
        {#if !connected}<div>Connect first to choose variables.</div>{/if}
      </div>
    {:else if mode === "grid"}
      <div class="grid" class:editing={editing && !app.narrow} class:narrow={app.narrow}
        style:grid-template-columns={app.narrow ? "1fr" : `repeat(${COLUMNS}, 1fr)`}
        style:grid-template-rows={app.narrow ? null : `repeat(${rows}, ${ROW_PX}px)`}>
        {#each app.narrow ? phoneOrder : widgets as widget (widget.id)}
          <!-- svelte-ignore a11y_no_static_element_interactions -->
          <div class="cell" data-widget={widget.id} style:grid-column={app.narrow ? "1 / -1" : `${widget.x + 1} / span ${widget.w}`}
            style:grid-row={app.narrow ? null : `${widget.y + 1} / span ${widget.h}`}
            style:height={app.narrow ? `${Math.max(1, widget.h) * ROW_PX * 0.9}px` : null}
            onpointerdown={(e) => pointerdown(e, widget, "move")}>
            <WidgetTile {widget} {editing} selected={editing && selected.includes(widget.id)}
              onsettings={() => openSettings(widget)} onremove={() => removeSelected([widget.id])} />
            {#if editing && !app.narrow}
              <!-- svelte-ignore a11y_no_static_element_interactions -->
              <div class="resize" onpointerdown={(e) => pointerdown(e, widget, "resize")}></div>
            {/if}
          </div>
        {/each}
      </div>
    {:else}
      <div class="freewrap" style:width="{canvas.width * scale}px" style:height="{canvas.height * scale}px">
        <div class="free" class:editing style:width="{canvas.width}px" style:height="{canvas.height}px"
          style:transform="scale({scale})" style:--snap="{Math.max(4, canvas.snap)}px">
          {#each widgets as widget (widget.id)}
            <!-- svelte-ignore a11y_no_static_element_interactions -->
            <div class="cell abs" data-widget={widget.id} style:left="{widget.x}px" style:top="{widget.y}px"
              style:width="{widget.w}px" style:height="{widget.h}px" onpointerdown={(e) => pointerdown(e, widget, "move")}>
              <WidgetTile {widget} {editing} selected={editing && selected.includes(widget.id)}
                onsettings={() => openSettings(widget)} onremove={() => removeSelected([widget.id])} />
              {#if editing && !app.narrow}
                <!-- svelte-ignore a11y_no_static_element_interactions -->
                <div class="resize" onpointerdown={(e) => pointerdown(e, widget, "resize")}></div>
              {/if}
            </div>
          {/each}
        </div>
      </div>
    {/if}
    {#if bandStyle}
      <div class="band" style:left="{bandStyle.left}px" style:top="{bandStyle.top}px" style:width="{bandStyle.width}px"
        style:height="{bandStyle.height}px"></div>
    {/if}
  </div>
</div>

{#if paletteOpen}
  <Modal title="Add a widget" onclose={() => (paletteOpen = false)} width={760}>
    <div class="palette">
      {#each CATEGORIES as category (category)}
        {@const types = WIDGET_TYPES.filter((t) => t.category === category)}
        {#if types.length}
          <h3>{category}</h3>
          <div class="types">
            {#each types as t (t.kind)}
              <button class="type" onclick={() => addType(t)} disabled={t.binding !== "none" && t.kind !== "logger" && !connected}
                title={t.binding !== "none" && !connected ? "Connect first to choose variables" : t.description}>
                <Icon name={t.icon} size={20} />
                <span class="tname">{t.title}</span>
                <span class="tdesc dim">{t.description}</span>
              </button>
            {/each}
          </div>
        {/if}
      {/each}
    </div>
  </Modal>
{/if}

{#if layoutOpen}
  <Modal title="Dashboard layout" onclose={() => (layoutOpen = false)} width={520}>
    <div class="col layoutform">
      <div class="field">Layout
        <div class="segmented">
          <button class:on={mode === "grid"} onclick={() => setMode("grid")}>Grid (12 columns)</button>
          <button class:on={mode === "free"} onclick={() => setMode("free")}>Free canvas</button>
        </div>
      </div>
      <div class="dim small">The grid adapts to the window and shows one column on phones. The free canvas places widgets
        in pixels, e.g. on top of an SVG picture of the board; it is scaled down to fit narrow windows.
        Alt while dragging moves without the snap.</div>
      {#if mode === "free"}
        <div class="row">
          <label class="field">Width (px) <input type="number" min="200" value={canvas.width} onchange={(e) => setCanvas("width", Number(e.currentTarget.value))} /></label>
          <label class="field">Height (px) <input type="number" min="150" value={canvas.height} onchange={(e) => setCanvas("height", Number(e.currentTarget.value))} /></label>
          <label class="field">Snap (px) <input type="number" min="1" max="100" value={canvas.snap} onchange={(e) => setCanvas("snap", Number(e.currentTarget.value))} /></label>
        </div>
      {/if}
      <label class="field">Read the variables every (ms)
        <input type="number" min="20" step="10" value={Math.round(pollS * 1000)} onchange={(e) => setPoll(Number(e.currentTarget.value))} />
      </label>
    </div>
    {#snippet footer()}<button class="primary" onclick={() => (layoutOpen = false)}>Close</button>{/snippet}
  </Modal>
{/if}

{#if settingsFor}
  <WidgetSettings widget={settingsFor} sameKind={sameKindSelected} onsave={saveSettings} onclose={() => (settingsFor = null)} />
{/if}

<VariablePicker />
<FileBrowser />
<Toasts />

<style>
  .page {
    height: 100%;
    display: flex;
    flex-direction: column;
  }

  .bar {
    position: sticky;
    top: 0;
    z-index: 5;
    gap: 10px;
    height: 56px;
    flex: none;
    padding: 0 16px;
    background: var(--bg-elev);
    border-bottom: 1px solid var(--border);
  }

  /* Read/write is the normal state; Read only (the exception, e.g. during a test) is marked blue */
  .page.readonly .bar {
    box-shadow: inset 0 -3px 0 var(--info);
  }

  .bar.hidden {
    display: none;
  }

  /* fullscreen: only the widgets; a blue frame in Read only, because the header is out of sight */
  .page.fullscreen.readonly {
    box-shadow: inset 0 0 0 3px var(--info);
  }

  .fsbar {
    position: fixed;
    top: 10px;
    right: 12px;
    z-index: 20;
    gap: 8px;
    padding: 6px 8px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: color-mix(in srgb, var(--bg-elev) 92%, transparent);
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.3);
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.25s;
  }

  .fsbar.visible {
    opacity: 1;
    pointer-events: auto;
  }

  .file {
    max-width: 280px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 600;
  }

  .modified {
    color: var(--warn);
    font-size: 14px;
    margin-left: -4px;
  }

  .filebtn {
    width: 32px;
    height: 30px;
  }

  .filebtn:disabled {
    opacity: 0.35;
  }

  .restorebtn {
    position: relative;
    width: 34px;
  }

  .restorebtn:disabled {
    opacity: 0.35;
  }

  .count {
    position: absolute;
    top: 1px;
    right: 0;
    min-width: 15px;
    height: 15px;
    padding: 0 3px;
    border-radius: 8px;
    background: var(--warn);
    color: #111;
    font-size: 10px;
    font-weight: 700;
    line-height: 15px;
  }

  .modes button {
    width: 40px;
    padding: 0;
  }

  .access button {
    gap: 6px;
    padding: 0 10px;
  }

  .access.small button {
    width: 36px;
    padding: 0;
  }

  /* Read only is blue when on: nothing is written to the target */
  .access .ro.on {
    background: var(--info);
    border-color: var(--info);
    color: #111;
    box-shadow: none;
  }

  .access.small button {
    height: 28px;
    font-size: 12px;
  }

  .tools {
    flex: none;
    gap: 4px;
    padding: 4px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-elev);
    flex-wrap: wrap;
    align-items: center;
  }

  .tools .small {
    height: 26px;
    font-size: 12px;
  }

  /* texts of the toolbar on the middle line of its 26 px buttons */
  .tools > span:not(.sep) {
    line-height: 26px;
  }

  .sep {
    width: 1px;
    height: 18px;
    background: var(--border);
    margin: 0 6px;
  }

  .area {
    flex: 1;
    min-height: 0;
    overflow: auto;
    position: relative;
  }

  .grid {
    display: grid;
    gap: 10px;
    padding: 16px;
    min-height: 100%;
  }

  .grid.editing {
    background-image: linear-gradient(var(--grid) 1px, transparent 1px);
    background-size: 100% 94px;
    background-position: 0 16px;
  }

  .freewrap {
    margin: 16px;
    position: relative;
  }

  .free {
    position: absolute;
    left: 0;
    top: 0;
    transform-origin: 0 0;
    border: 1px solid var(--border);
    border-radius: 6px;
  }

  .free.editing {
    background-image: radial-gradient(circle, var(--grid) 1px, transparent 1.2px);
    background-size: max(20px, var(--snap)) max(20px, var(--snap));
  }

  .cell {
    position: relative;
    min-width: 0;
    min-height: 0;
    touch-action: manipulation;
  }

  .cell.abs {
    position: absolute;
  }

  .grid.editing .cell,
  .free.editing .cell {
    touch-action: none;
  }

  .resize {
    position: absolute;
    right: 2px;
    bottom: 2px;
    width: 16px;
    height: 16px;
    cursor: nwse-resize;
    border-right: 3px solid var(--text-dim);
    border-bottom: 3px solid var(--text-dim);
    border-radius: 0 0 6px 0;
    z-index: 2;
  }

  .band {
    position: absolute;
    border: 1px solid var(--accent);
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    pointer-events: none;
    z-index: 10;
  }

  .empty {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    color: var(--text-dim);
    text-align: center;
    padding: 24px;
  }

  .grid.narrow {
    padding: 8px;
    gap: 8px;
  }

  .palette h3 {
    margin: 12px 0 6px;
  }

  .palette h3:first-child {
    margin-top: 0;
  }

  .types {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 8px;
  }

  .type {
    height: auto;
    display: grid;
    grid-template-columns: 24px 1fr;
    grid-template-rows: auto auto;
    column-gap: 8px;
    row-gap: 2px;
    align-items: start;
    text-align: left;
    padding: 8px 10px;
    justify-content: stretch;
  }

  .type :global(svg) {
    grid-row: 1 / span 2;
    margin-top: 2px;
  }

  .tname {
    font-weight: 600;
  }

  .tdesc {
    font-size: 11.5px;
    line-height: 1.3;
    white-space: normal;
  }

  .layoutform {
    gap: 12px;
  }

  .small {
    font-size: 12.5px;
  }

  @media (max-width: 760px) {
    .bar {
      height: auto;
      min-height: 52px;
      flex-wrap: wrap;
      padding: 6px 10px;
      gap: 6px;
    }

    .bar h2 {
      font-size: 16px;
    }

    .access:not(.small) button {
      height: 40px;
    }

    .freewrap {
      margin: 8px;
    }
  }
</style>
