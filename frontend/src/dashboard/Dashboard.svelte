<script lang="ts">
  // Dashboard: its own page (/dashboard) on the same backend. Edit mode arranges the tiles on a grid,
  // run mode is fixed and touch-friendly. Writes need Arm; Restore writes the old values back.
  import { onMount } from "svelte";
  import FileBrowser from "../components/FileBrowser.svelte";
  import Icon from "../components/Icon.svelte";
  import Modal from "../components/Modal.svelte";
  import Toasts from "../components/Toasts.svelte";
  import VariablePicker from "../components/VariablePicker.svelte";
  import { api, errorText } from "../lib/api";
  import { describe } from "../lib/describe.svelte";
  import { basename, dirname, pickFile } from "../lib/files.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { app, applyTheme, onEvent, startApp, theme, toast, valueKey } from "../lib/state.svelte";
  import type { Widget } from "../lib/types";
  import WidgetTile from "./WidgetTile.svelte";

  const COLUMNS = 12;
  const ROW_PX = 84;
  const GAP_PX = 10;
  const HISTORY = 240;
  const KINDS = ["auto", "bool", "enum", "bits", "int", "float", "gauge", "trend", "array", "label"];

  let editing = $state(false);
  let currentTheme = $state(theme());
  let settings = $state<Widget | null>(null);
  let grid: HTMLDivElement | undefined = $state();
  let history = $state<Record<string, number[]>>({});
  let drag: { id: string; mode: "move" | "resize"; startX: number; startY: number; orig: Widget } | null = null;
  let layout = $state<Widget[]>([]);
  let synced = "";

  onMount(() => {
    startApp(["status", "settings", "dashboard_state", "dashboard_values", "error", "session"]).catch((e) => toast(errorText(e), "error"));
    return onEvent((topic, data) => {
      if (topic !== "dashboard_values") return;
      for (const [key, v] of Object.entries(data.values as Record<string, any>)) {
        if (typeof v !== "number") continue;
        const h = history[key] ?? [];
        h.push(v);
        if (h.length > HISTORY) h.splice(0, h.length - HISTORY);
        history[key] = h;
      }
    });
  });

  $effect(() => {
    const widgets = app.dashboard?.widgets;
    if (!widgets) return;
    const key = JSON.stringify(widgets);
    if (key !== synced && !drag) {
      synced = key;
      layout = JSON.parse(key);
      if (!layout.length && !editing) editing = true;
    }
  });

  async function saveLayout() {
    synced = JSON.stringify(layout);
    try {
      await api.put("/api/dashboard", { widgets: $state.snapshot(layout), poll_s: app.dashboard?.poll_s ?? 0.1 });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  function freeSpot(w: number, h: number): { x: number; y: number } {
    for (let y = 0; y < 200; y++) {
      for (let x = 0; x + w <= COLUMNS; x++) {
        const hit = layout.some((o) => x < o.x + o.w && x + w > o.x && y < o.y + o.h && y + h > o.y);
        if (!hit) return { x, y };
      }
    }
    return { x: 0, y: 0 };
  }

  async function addWidgets() {
    const picked = await pickVariables({ title: "Add to the dashboard", multiple: true });
    for (const p of picked) {
      const d = await api.get("/api/variable", { name: p.name, sfr: p.sfr }).catch(() => null);
      const kind = d?.kind ?? "int";
      const size = kind === "array" ? { w: 4, h: 2 } : kind === "bits" ? { w: 4, h: 2 } : kind === "enum" ? { w: 4, h: 2 } : { w: 3, h: 2 };
      const spot = freeSpot(size.w, size.h);
      try {
        const widget = await api.post<Widget>("/api/dashboard/widgets", { name: p.name, sfr: p.sfr, kind: "auto", ...spot, ...size });
        // the dashboard_state event may already have added it
        layout = [...layout.filter((w) => w.id !== widget.id), widget];
      } catch (e) {
        toast(errorText(e), "error");
      }
    }
  }

  async function removeWidget(widget: Widget) {
    await api.del(`/api/dashboard/widgets/${widget.id}`).catch((e) => toast(errorText(e), "error"));
  }

  async function saveSettings() {
    if (!settings) return;
    const clean = { ...settings };
    for (const key of ["minimum", "maximum", "step"] as const) {
      const v = clean[key] as unknown;
      clean[key] = v === "" || v === null || v === undefined || Number.isNaN(Number(v)) ? null : Number(v);
    }
    clean.ramp_rate = Number(clean.ramp_rate) || 0;
    try {
      await api.post("/api/dashboard/widgets", clean);
      settings = null;
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function arm() {
    await api.post(app.dashboard?.armed ? "/api/dashboard/disarm" : "/api/dashboard/arm").catch((e) => toast(errorText(e), "error"));
  }

  async function restore() {
    try {
      const result = await api.post("/api/dashboard/restore");
      toast(result.restored.length ? `Restored ${result.restored.join(", ")}` : "Nothing to restore", "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  let dashboardFile = $state(localStorage.getItem("pyx2cscope-dashboard-file") ?? "");

  async function openDashboard() {
    const path = await pickFile("open", "dashboard", { title: "Open a dashboard", directory: dirname(dashboardFile) });
    if (!path) return;
    try {
      await api.post("/api/dashboard/open", { path });
      dashboardFile = path;
      localStorage.setItem("pyx2cscope-dashboard-file", path);
      toast(`Dashboard ${basename(path)} loaded`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function saveDashboard() {
    const name = basename(dashboardFile) || `${app.status?.session_name || "dashboard"}.x2cd.json`;
    const path = await pickFile("save", "dashboard", { title: "Save the dashboard", filename: name,
      directory: dirname(dashboardFile || app.status?.params.elf_file || "") });
    if (!path) return;
    try {
      const result = await api.post("/api/dashboard/save", { path });
      dashboardFile = result.path;
      localStorage.setItem("pyx2cscope-dashboard-file", result.path);
      toast(`Saved ${basename(result.path)}`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  function toggleTheme() {
    currentTheme = currentTheme === "dark" ? "light" : "dark";
    applyTheme(currentTheme);
  }

  // ---------------------------------------------------------------- drag & resize (edit mode)

  function cell() {
    const width = grid?.clientWidth ?? 1200;
    return { w: (width - GAP_PX * (COLUMNS - 1)) / COLUMNS + GAP_PX, h: ROW_PX + GAP_PX };
  }

  function pointerdown(event: PointerEvent, widget: Widget, mode: "move" | "resize") {
    if (!editing || app.narrow) return;
    const target = event.target as HTMLElement;
    if (mode === "move" && target.closest("button, input, select")) return;
    drag = { id: widget.id, mode, startX: event.clientX, startY: event.clientY, orig: { ...widget } };
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    event.preventDefault();
    event.stopPropagation();
  }

  function pointermove(event: PointerEvent) {
    if (!drag) return;
    const c = cell();
    const dx = Math.round((event.clientX - drag.startX) / c.w);
    const dy = Math.round((event.clientY - drag.startY) / c.h);
    const w = layout.find((o) => o.id === drag!.id);
    if (!w) return;
    if (drag.mode === "move") {
      w.x = Math.max(0, Math.min(COLUMNS - w.w, drag.orig.x + dx));
      w.y = Math.max(0, drag.orig.y + dy);
    } else {
      w.w = Math.max(2, Math.min(COLUMNS - w.x, drag.orig.w + dx));
      w.h = Math.max(1, drag.orig.h + dy);
    }
  }

  function pointerup() {
    if (!drag) return;
    drag = null;
    saveLayout();
  }

  // on phones: one column, in reading order of the desktop layout
  const phoneOrder = $derived([...layout].sort((a, b) => a.y - b.y || a.x - b.x));
  const rows = $derived(Math.max(4, ...layout.map((w) => w.y + w.h)));
  const changedCount = $derived(app.dashboard?.changed.length ?? 0);
  const armed = $derived(!!app.dashboard?.armed);
</script>

<svelte:window onpointermove={pointermove} onpointerup={pointerup} />

<div class="page" class:armed>
  <header class="bar row">
    <img src="/logo.png" width="32" height="32" alt="pyX2Cscope" />
    <h2>Dashboard</h2>
    <span class="dim">{app.status?.session_name || ""}</span>
    <span class="grow"></span>
    {#if !app.socketOpen}<span class="badge err"><span class="dot"></span>backend not reachable</span>{/if}
    <span class="badge" class:ok={app.status?.connected}><span class="dot"></span>{app.status?.connected ? "connected" : "not connected"}</span>
    <button class="arm" class:on={armed} onclick={arm} disabled={!app.status?.connected}
      title={armed ? "Disarm: no more writes" : "Arm: allow writes from the dashboard"}>
      <Icon name={armed ? "unlock" : "lock"} /> {armed ? "Armed" : "Arm"}
    </button>
    <button onclick={restore} disabled={!changedCount} title="Write back every value changed since arming, then disarm">
      <Icon name="undo" /> Restore{changedCount ? ` (${changedCount})` : ""}
    </button>
    <div class="segmented">
      <button class:on={!editing} onclick={() => (editing = false)}>Run</button>
      <button class:on={editing} onclick={() => (editing = true)}><Icon name="edit" size={14} /> Edit</button>
    </div>
    {#if editing}
      <button class="primary" onclick={addWidgets}><Icon name="plus" /> Add</button>
      <button onclick={openDashboard} title="Open a dashboard file"><Icon name="folder" /> Open</button>
      <button onclick={saveDashboard} title="Save the dashboard to a file (the session keeps it as well)"><Icon name="save" /> Save</button>
    {/if}
    <button class="ghost icon" onclick={toggleTheme} title="Light / dark"><Icon name={currentTheme === "dark" ? "sun" : "moon"} /></button>
  </header>

  {#if layout.length}
    <div class="grid" bind:this={grid} class:editing={editing && !app.narrow} class:narrow={app.narrow}
      style:grid-template-columns={app.narrow ? "1fr" : `repeat(${COLUMNS}, 1fr)`}
      style:grid-template-rows={app.narrow ? null : `repeat(${rows}, ${ROW_PX}px)`}>
      {#each app.narrow ? phoneOrder : layout as widget (widget.id)}
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <div class="cell" style:grid-column={app.narrow ? "1 / -1" : `${widget.x + 1} / span ${widget.w}`}
          style:grid-row={app.narrow ? null : `${widget.y + 1} / span ${widget.h}`}
          style:height={app.narrow ? `${Math.max(1, widget.h) * ROW_PX * 0.9}px` : null}
          onpointerdown={(e) => pointerdown(e, widget, "move")}>
          <WidgetTile {widget} {editing} history={history[valueKey(widget.name, widget.sfr)] ?? []}
            onsettings={() => (settings = { ...widget })} onremove={() => removeWidget(widget)} />
          {#if editing && !app.narrow}
            <!-- svelte-ignore a11y_no_static_element_interactions -->
            <div class="resize" onpointerdown={(e) => pointerdown(e, widget, "resize")}></div>
          {/if}
        </div>
      {/each}
    </div>
  {:else}
    <div class="empty">
      <Icon name="grid" size={36} />
      <div>The dashboard is empty.</div>
      <div>Press <b>Add</b> to place variables; the control is chosen from the variable type.</div>
      <button class="primary" onclick={addWidgets} disabled={!app.status?.connected}><Icon name="plus" /> Add variables</button>
      {#if !app.status?.connected}<div>Connect in the main window first.</div>{/if}
    </div>
  {/if}
</div>

{#if settings}
  {@const d = describe(settings.name, settings.sfr)}
  <Modal title="Widget: {settings.name}" onclose={() => (settings = null)} width={520}>
    <div class="form">
      <label class="field">Label <input bind:value={settings.label} placeholder={settings.name} /></label>
      <label class="field">Kind
        <select bind:value={settings.kind}>{#each KINDS as k (k)}<option value={k}>{k === "auto" ? `auto (${d?.kind ?? "?"})` : k}</option>{/each}</select>
      </label>
      <label class="field">Unit <input bind:value={settings.unit} /></label>
      <label class="field">Step <input type="number" step="any" bind:value={settings.step} placeholder="auto" /></label>
      <label class="field">Minimum <input type="number" step="any" bind:value={settings.minimum} placeholder={String(d?.minimum ?? "")} /></label>
      <label class="field">Maximum <input type="number" step="any" bind:value={settings.maximum} placeholder={String(d?.maximum ?? "")} /></label>
      <label class="field">Ramp rate (units/s, 0 = jump) <input type="number" min="0" step="any" bind:value={settings.ramp_rate} /></label>
      <label class="field">Writable
        <label class="switch"><input type="checkbox" bind:checked={settings.writable} /><span></span></label></label>
    </div>
    <div class="dim note">Writes outside minimum/maximum are rejected by the backend. With a ramp rate, the value moves to the target at this rate.</div>
    {#snippet footer()}
      <button onclick={() => (settings = null)}>Cancel</button>
      <button class="primary" onclick={saveSettings}>Save</button>
    {/snippet}
  </Modal>
{/if}

<VariablePicker />
<FileBrowser />
<Toasts />

<style>
  .page {
    min-height: 100%;
    display: flex;
    flex-direction: column;
  }

  .bar {
    position: sticky;
    top: 0;
    z-index: 5;
    gap: 10px;
    height: 56px;
    padding: 0 16px;
    background: var(--bg-elev);
    border-bottom: 1px solid var(--border);
  }

  .page.armed .bar {
    box-shadow: inset 0 -3px 0 var(--warn);
  }

  .arm {
    min-width: 96px;
    font-weight: 600;
  }

  .arm.on {
    background: var(--warn);
    border-color: var(--warn);
    color: #111;
  }

  .grid {
    display: grid;
    gap: 10px;
    padding: 16px;
  }

  .grid.editing {
    background-image: linear-gradient(var(--grid) 1px, transparent 1px);
    background-size: 100% 94px;
    background-position: 0 16px;
  }

  .cell {
    position: relative;
    min-width: 0;
    min-height: 0;
    touch-action: manipulation;
  }

  .grid.editing .cell {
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
  }

  .grid.narrow {
    padding: 8px;
    gap: 8px;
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

    .arm {
      min-width: 84px;
      height: 40px;
    }

    .form {
      grid-template-columns: 1fr;
    }
  }

  .form {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px 14px;
  }

  .note {
    font-size: 12.5px;
  }
</style>
