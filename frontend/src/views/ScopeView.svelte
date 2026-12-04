<script lang="ts">
  import type uPlot from "uplot";
  import Icon from "../components/Icon.svelte";
  import Plot, { type SeriesSpec } from "../components/Plot.svelte";
  import { api, errorText } from "../lib/api";
  import { channelColor } from "../lib/colors";
  import { pickFile } from "../lib/files.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { recording } from "../lib/streamstore.svelte";
  import { app, toast } from "../lib/state.svelte";
  import type { ScopeConfig } from "../lib/types";

  let { visible }: { visible: boolean } = $props();

  const MAX_CHANNELS = 8;
  const ROLL_WINDOWS = [0.1, 0.5, 1, 2, 5, 10, 30, 60];
  const REDRAW_MS = 40;

  let config = $state<ScopeConfig>({ channels: [], trigger: { enabled: false, channel: "", level: 0, edge: "rising", delay: 0 }, sample_time: 1 });
  let synced = "";
  let mode = $state<"capture" | "roll">("capture");
  let rollWindow = $state(2);
  let rollData = $state<uPlot.AlignedData>([[]]);
  let rollRange = $state<[number, number] | null>(null);

  $effect(() => {
    const remote = app.scope?.config;
    if (!remote) return;
    const key = JSON.stringify(remote);
    if (key !== synced) {
      synced = key;
      config = JSON.parse(key);
    }
  });

  let saveTimer: ReturnType<typeof setTimeout> | undefined;
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(async () => {
      try {
        synced = JSON.stringify(config);
        await api.put("/api/scope/config", $state.snapshot(config));
      } catch (e) {
        toast(errorText(e), "error");
      }
    }, 150);
  }

  async function addChannels() {
    const free = MAX_CHANNELS - config.channels.length;
    if (free <= 0) return toast("The scope has at most 8 channels", "error");
    const picked = await pickVariables({ title: "Add scope channels", multiple: true, max: free });
    for (const p of picked) {
      if (!config.channels.some((c) => c.name === p.name && c.sfr === p.sfr)) {
        config.channels.push({ name: p.name, sfr: p.sfr, gain: 1, offset: 0, visible: true });
      }
    }
    if (!config.trigger.channel && config.channels.length) config.trigger.channel = config.channels[0].name;
    save();
  }

  function removeChannel(index: number) {
    const [removed] = config.channels.splice(index, 1);
    if (removed && config.trigger.channel === removed.name) config.trigger.channel = config.channels[0]?.name ?? "";
    save();
  }

  async function start(single: boolean) {
    try {
      clearTimeout(saveTimer);
      await api.put("/api/scope/config", $state.snapshot(config));
      await api.post("/api/scope/start", { single });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function stop() {
    await api.post("/api/scope/stop").catch((e) => toast(errorText(e), "error"));
  }

  async function exportCsv() {
    const path = await pickFile("save", "csv", { title: "Save capture as CSV", filename: "capture.csv" });
    if (!path) return;
    try {
      const result = await api.post("/api/scope/export", { path });
      toast(`Saved ${result.samples} samples to ${result.path}`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // ---------------------------------------------------------------- roll mode (scope streaming)

  async function startRoll() {
    const channels = config.channels.map((c) => ({ name: c.name, sfr: c.sfr }));
    if (!channels.length) return toast("Add channels first", "error");
    try {
      await api.post("/api/stream/start", { channels, stream_sample_time: config.sample_time, auto_stream_sample_time: true });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function stopRoll() {
    await api.post("/api/stream/stop").catch((e) => toast(errorText(e), "error"));
  }

  const rollChannels = $derived(app.stream?.channels ?? []);
  const rolling = $derived(!!app.stream?.running);

  $effect(() => {
    if (mode !== "roll" || !visible) return;
    const timer = setInterval(() => {
      const buffer = recording.buffer;
      if (!buffer || !buffer.length) return;
      const t1 = buffer.tEnd;
      const t0 = t1 - rollWindow;
      const width = 1600;
      const series = buffer.window(t0, t1, width);
      const gains = buffer.channels.map((name) => config.channels.find((c) => c.name === name) ?? { gain: 1, offset: 0 });
      rollData = [series.x, ...series.y.map((ys, i) => ys.map((v) => (v === null ? null : v * gains[i].gain + gains[i].offset)))] as uPlot.AlignedData;
      rollRange = [t0, t1];
    }, REDRAW_MS);
    return () => clearInterval(timer);
  });

  // ---------------------------------------------------------------- plot data

  function colorOf(index: number) {
    return config.channels[index]?.color || channelColor(index);
  }

  function setColor(index: number, color: string) {
    config.channels[index].color = color;
    save();
  }

  /** Legend click in the plot: store it in the channel, so the next capture keeps it. */
  function toggleFromLegend(names: string[], index: number, show: boolean) {
    const channel = config.channels.find((c) => c.name === names[index]);
    if (!channel || channel.visible === show) return;
    channel.visible = show;
    save();
  }

  const captureNames = $derived(Object.keys(app.capture?.channels ?? {}));

  const captureSeries = $derived<SeriesSpec[]>(captureNames.map((name, i) => {
    const index = config.channels.findIndex((c) => c.name === name);
    return { label: name, color: index >= 0 ? colorOf(index) : channelColor(i), show: index >= 0 ? config.channels[index].visible : true };
  }));

  const captureData = $derived.by<uPlot.AlignedData>(() => {
    const capture = app.capture;
    if (!capture) return [[]];
    const x = Array.from({ length: capture.samples }, (_, i) => capture.t0 + i * capture.dt);
    return [x, ...Object.values(capture.channels)] as uPlot.AlignedData;
  });

  const rollSeries = $derived<SeriesSpec[]>(rollChannels.map((name) => {
    const index = config.channels.findIndex((c) => c.name === name);
    return { label: name, color: colorOf(index >= 0 ? index : 0), show: index >= 0 ? config.channels[index].visible : true };
  }));

  const running = $derived(app.scope?.state !== "idle" && !!app.scope);
  const connected = $derived(!!app.status?.connected);
  const duration = $derived(app.capture ? app.capture.samples * app.capture.dt : 0);

  // ---------------------------------------------------------------- width of the setup panel (drag the divider)

  const PANEL_KEY = "pyx2cscope-scope-panel";
  const MIN_PANEL_PX = 220;
  const MAX_PANEL_PX = 640;
  const DEFAULT_PANEL_PX = 300;
  let panelWidth = $state(Number(localStorage.getItem(PANEL_KEY)) || DEFAULT_PANEL_PX);
  let layout: HTMLDivElement | undefined = $state();
  let resizing = false;

  function resizeStart(event: PointerEvent) {
    resizing = true;
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
  }

  function resizeMove(event: PointerEvent) {
    if (!resizing || !layout) return;
    const left = layout.getBoundingClientRect().left;
    panelWidth = Math.round(Math.min(MAX_PANEL_PX, Math.max(MIN_PANEL_PX, event.clientX - left)));
  }

  function resizeEnd() {
    if (!resizing) return;
    resizing = false;
    localStorage.setItem(PANEL_KEY, String(panelWidth));
  }

  function fmt(seconds: number) {
    if (seconds < 1e-3) return `${+(seconds * 1e6).toPrecision(4)} µs`;
    if (seconds < 1) return `${+(seconds * 1e3).toPrecision(4)} ms`;
    return `${+seconds.toPrecision(4)} s`;
  }
</script>

<div class="layout" bind:this={layout}>
  <aside class="panel col" style:width="{panelWidth}px">
    <div class="segmented modes">
      <button class:on={mode === "capture"} onclick={() => (mode = "capture")}>Capture</button>
      <button class:on={mode === "roll"} onclick={() => (mode = "roll")} disabled={connected && !app.status?.streaming}
        title={connected && !app.status?.streaming ? "Roll mode needs firmware with scope streaming" : "Continuous rolling view (scope streaming)"}>Roll</button>
    </div>

    <!-- run controls first and sticky: always reachable, also in the Workbench and on short screens -->
    <div class="controls">
      {#if mode === "capture"}
        <div class="row">
          <button class="grow" onclick={() => start(true)} disabled={!connected || !config.channels.length || running}><Icon name="single" /> Single</button>
          {#if running}
            <button class="grow primary" onclick={stop}><Icon name="stop" /> Stop</button>
          {:else}
            <button class="grow primary" onclick={() => start(false)} disabled={!connected || !config.channels.length}><Icon name="play" /> Run</button>
          {/if}
        </div>
      {:else}
        <div class="row">
          {#if rolling}
            <button class="grow primary" onclick={stopRoll}><Icon name="stop" /> Stop</button>
          {:else}
            <button class="grow primary" onclick={startRoll} disabled={!connected || !config.channels.length || !app.status?.streaming}><Icon name="play" /> Roll</button>
          {/if}
        </div>
      {/if}
    </div>

    {#if mode === "roll"}
      <div class="dim hint">Roll draws the scope channels without stopping: the trace scrolls through a fixed time window,
        like the roll mode of an oscilloscope. It uses scope streaming, as the Stream view does (one stream at a time);
        the Stream view keeps the whole recording to look back and export it.</div>
    {/if}
    <div class="row"><h3 class="grow">Channels</h3><span class="dim small">{config.channels.length}/8</span></div>
    <div class="channels col">
      {#each config.channels as channel, i (channel.name + channel.sfr)}
        <div class="channel">
          <div class="row">
            <input type="color" class="swatch" value={colorOf(i)} oninput={(e) => setColor(i, e.currentTarget.value)}
              title="Trace colour" aria-label="Trace colour" />
            <button class="ghost small icon" class:off={!channel.visible} onclick={() => { channel.visible = !channel.visible; save(); }}
              title={channel.visible ? "Hide trace" : "Show trace"} aria-label="Show / hide"><Icon name="eye" size={13} /></button>
            <span class="mono grow cname" class:off={!channel.visible} title={channel.name}>{channel.name}</span>
            <button class="ghost small icon danger" onclick={() => removeChannel(i)} title="Remove"><Icon name="x" size={13} /></button>
          </div>
          <div class="row gain">
            <label class="row dim">gain<input type="number" step="any" bind:value={channel.gain} onchange={save} /></label>
            <label class="row dim">offset<input type="number" step="any" bind:value={channel.offset} onchange={save} /></label>
          </div>
        </div>
      {/each}
      <button onclick={addChannels} disabled={config.channels.length >= MAX_CHANNELS}><Icon name="plus" /> Add channels</button>
    </div>

    {#if mode === "capture"}
      <div class="row"><h3 class="grow">Trigger</h3>
        <label class="switch"><input type="checkbox" bind:checked={config.trigger.enabled} onchange={save} /><span></span></label></div>
      <div class="col" class:disabled={!config.trigger.enabled}>
        <label class="field">Source
          <select bind:value={config.trigger.channel} onchange={save} disabled={!config.trigger.enabled}>
            {#each config.channels as c (c.name)}<option value={c.name}>{c.name}</option>{/each}
          </select>
        </label>
        <div class="row">
          <label class="field grow">Level <input type="number" step="any" bind:value={config.trigger.level} onchange={save} disabled={!config.trigger.enabled} /></label>
          <label class="field">Edge
            <div class="segmented">
              <button class:on={config.trigger.edge === "rising"} disabled={!config.trigger.enabled} onclick={() => { config.trigger.edge = "rising"; save(); }}>↗ rising</button>
              <button class:on={config.trigger.edge === "falling"} disabled={!config.trigger.enabled} onclick={() => { config.trigger.edge = "falling"; save(); }}>↘ falling</button>
            </div>
          </label>
        </div>
        <label class="field">Delay (samples; &gt; 0 keeps samples before the trigger)
          <input type="number" step="1" bind:value={config.trigger.delay} onchange={save} disabled={!config.trigger.enabled} />
        </label>
      </div>
    {/if}

    <h3>Sampling</h3>
    <label class="field">{mode === "capture" ? "Sample factor (store every n-th sample)" : "Stream sample factor (start value)"}
      <input type="number" min="1" step="1" bind:value={config.sample_time} onchange={save} />
    </label>
    {#if mode === "roll"}
      <label class="field">Window
        <select bind:value={rollWindow}>{#each ROLL_WINDOWS as w (w)}<option value={w}>{fmt(w)}</option>{/each}</select>
      </label>
    {/if}
  </aside>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="divider" onpointerdown={resizeStart} onpointermove={resizeMove} onpointerup={resizeEnd}
    ondblclick={() => { panelWidth = DEFAULT_PANEL_PX; localStorage.setItem(PANEL_KEY, String(panelWidth)); }}
    title="Drag to resize, double-click for the default width"></div>

  <section class="main col">
    <div class="plotcard card">
      {#if mode === "capture"}
        {#if app.capture}
          <Plot series={captureSeries} data={captureData} ontoggle={(i, show) => toggleFromLegend(captureNames, i, show)} />
        {:else}
          <div class="empty"><Icon name="scope" size={32} /><div>No capture yet.</div>
            <div>Add channels, then <b>Single</b> for one capture or <b>Run</b> for continuous captures.</div></div>
        {/if}
      {:else if rollChannels.length}
        <Plot series={rollSeries} data={rollData} xRange={rollRange} ontoggle={(i, show) => toggleFromLegend(rollChannels, i, show)} />
      {:else}
        <div class="empty"><Icon name="stream" size={32} /><div>Roll mode shows the scope channels continuously.</div>
          <div>It uses scope streaming (firmware with <span class="mono">X2Cscope_EnableStreaming()</span>).</div></div>
      {/if}
    </div>
    <div class="row status dim">
      {#if mode === "capture"}
        <span class="badge" class:ok={running}><span class="dot"></span>{app.scope?.state ?? "idle"}</span>
        {#if app.capture}
          <span>{app.capture.samples} samples</span><span>Δt {fmt(app.capture.dt)}</span><span>length {fmt(duration)}</span>
          <span>capture #{app.capture.capture}</span>
        {/if}
        <span class="grow"></span>
        <button class="small" onclick={exportCsv} disabled={!app.capture}><Icon name="download" size={14} /> CSV</button>
      {:else}
        <span class="badge" class:ok={rolling}><span class="dot"></span>{rolling ? "streaming" : "stopped"}</span>
        {#if app.stream}
          <span>{Math.round(app.stream.rate)} samples/s</span><span>sample factor {app.stream.stream_sample_time}</span>
          {#if app.stream.lost}<span class="warn">lost {app.stream.lost}</span>{/if}
          {#if app.stream.stop_reason && !rolling}<span>{app.stream.stop_reason}</span>{/if}
        {/if}
      {/if}
    </div>
  </section>
</div>

<style>
  .layout {
    display: flex;
    height: 100%;
    min-height: 480px;
  }

  .panel {
    flex: none;
    padding: 14px;
    gap: 10px;
    background: var(--bg-elev);
    overflow: auto;
  }

  .divider {
    width: 7px;
    flex: none;
    cursor: ew-resize;
    background: var(--border);
    opacity: 0.6;
    touch-action: none;
  }

  .divider:hover {
    opacity: 1;
    background: var(--info);
  }

  .modes {
    align-self: stretch;
  }

  .modes button {
    flex: 1;
  }

  .channels {
    gap: 6px;
  }

  .channel {
    padding: 6px 8px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
  }

  .controls {
    position: sticky;
    top: -14px;                 /* the panel padding */
    z-index: 1;
    margin: 0 -14px;
    padding: 6px 14px;
    background: var(--bg-elev);
    border-bottom: 1px solid var(--border);
  }

  .swatch {
    width: 16px;
    height: 16px;
    min-width: 16px;
    padding: 0;
    border: 0;
    border-radius: 4px;
    background: none;
    cursor: pointer;
  }

  .swatch::-webkit-color-swatch-wrapper {
    padding: 0;
  }

  .swatch::-webkit-color-swatch {
    border: 0;
    border-radius: 4px;
  }

  .swatch::-moz-color-swatch {
    border: 0;
    border-radius: 4px;
  }

  .off {
    opacity: 0.35;
  }

  .cname {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .gain {
    margin-top: 4px;
    font-size: 11.5px;
  }

  .gain input {
    width: 72px;
    height: 24px;
    padding: 0 6px;
  }

  .disabled {
    opacity: 0.5;
  }

  .hint {
    font-size: 12px;
    line-height: 1.4;
  }

  @media (max-width: 760px) {
    .layout {
      flex-direction: column;
      height: auto;
    }

    .divider {
      display: none;
    }

    .panel {
      width: 100% !important;
      border-right: 0;
      border-bottom: 1px solid var(--border);
      overflow: visible;
    }

    .main {
      padding: 8px;
      order: -1;              /* plot first, settings below */
    }

    .plotcard {
      flex: none;
      height: 55vh;
    }

    .status {
      flex-wrap: wrap;
      gap: 8px;
    }
  }

  .main {
    flex: 1;
    min-width: 0;
    padding: 14px;
    gap: 8px;
  }

  .plotcard {
    flex: 1;
    min-height: 0;
    padding: 10px 10px 4px;
  }

  .status {
    gap: 14px;
    font-size: 12.5px;
  }

  .small {
    font-size: 12px;
  }

  .warn {
    color: var(--warn);
  }
</style>
