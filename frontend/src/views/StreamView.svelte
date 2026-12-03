<script lang="ts">
  // Stream view: a detail plot of the selected time window (top) and an overview of the whole recording
  // with a draggable window (bottom). While following, the window shows the newest samples.
  import type uPlot from "uplot";
  import Icon from "../components/Icon.svelte";
  import Plot, { type SeriesSpec } from "../components/Plot.svelte";
  import { api, errorText } from "../lib/api";
  import { channelColor } from "../lib/colors";
  import { pickFile } from "../lib/files.svelte";
  import { pickVariables, type PickedVariable } from "../lib/picker.svelte";
  import { recording, setMaxSeconds } from "../lib/streamstore.svelte";
  import { app, toast } from "../lib/state.svelte";

  let { visible }: { visible: boolean } = $props();

  const MAX_CHANNELS = 8;
  const WINDOWS = [0.01, 0.05, 0.1, 0.5, 1, 2, 5, 10, 30, 60, 300];
  const LIMITS = [60, 300, 600, 1800, 3600];
  const REDRAW_MS = 40;
  const MIN_WINDOW = 1e-4;

  let channels = $state<PickedVariable[]>([]);
  let sampleTime = $state(1);
  let auto = $state(true);
  let follow = $state(true);
  let windowWidth = $state(2);
  let windowEnd = $state(0);
  let hidden = $state<Record<string, boolean>>({});
  let detailData = $state<uPlot.AlignedData>([[]]);
  let detailRange = $state<[number, number] | null>(null);
  let overviewData = $state<uPlot.AlignedData>([[]]);
  let overviewRange = $state<[number, number] | null>(null);
  let limit = $state(600);
  let overview: uPlot | null = null;
  let region: HTMLDivElement | null = null;
  let syncedChannels = "";

  $effect(() => {
    const s = app.stream;
    if (!s) return;
    const key = JSON.stringify([s.channels, s.sfr]);
    if (key !== syncedChannels) {
      syncedChannels = key;
      if (s.channels.length) channels = s.channels.map((name, i) => ({ name, sfr: !!s.sfr[i] }));
      sampleTime = s.stream_sample_time;
      auto = s.auto_stream_sample_time;
    }
  });

  $effect(() => setMaxSeconds(limit));

  async function addChannels() {
    const free = MAX_CHANNELS - channels.length;
    if (free <= 0) return toast("At most 8 stream channels", "error");
    const picked = await pickVariables({ title: "Add stream channels", multiple: true, max: free });
    for (const p of picked) if (!channels.some((c) => c.name === p.name && c.sfr === p.sfr)) channels.push(p);
  }

  async function start() {
    try {
      follow = true;
      await api.post("/api/stream/start", { channels: $state.snapshot(channels), stream_sample_time: sampleTime,
        auto_stream_sample_time: auto });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function stop() {
    await api.post("/api/stream/stop").catch((e) => toast(errorText(e), "error"));
  }

  async function exportCsv() {
    const path = await pickFile("save", "csv", { title: "Save the recording as CSV", filename: "stream.csv" });
    if (!path) return;
    try {
      const result = await api.post("/api/stream/export", { path });
      toast(`Saved ${result.samples} samples to ${result.path}`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // ---------------------------------------------------------------- drawing

  function currentWindow(): [number, number] | null {
    const buffer = recording.buffer;
    if (!buffer || !buffer.length) return null;
    const end = follow ? buffer.tEnd : Math.min(buffer.tEnd, Math.max(buffer.tStart + windowWidth, windowEnd));
    return [end - windowWidth, end];
  }

  function placeRegion() {
    if (!overview || !region) return;
    const w = currentWindow();
    if (!w) {
      region.style.display = "none";
      return;
    }
    const left = Math.max(0, overview.valToPos(w[0], "x"));
    const right = Math.min(overview.over.clientWidth, overview.valToPos(w[1], "x"));
    region.style.display = "block";
    region.style.left = `${left}px`;
    region.style.width = `${Math.max(4, right - left)}px`;
  }

  function redraw() {
    const buffer = recording.buffer;
    if (!buffer || !buffer.length) return;
    const w = currentWindow();
    if (!w) return;
    const detail = buffer.window(w[0], w[1], 2400);
    detailData = [detail.x, ...detail.y] as uPlot.AlignedData;
    detailRange = w;
    const all = buffer.overview(1600);
    overviewData = [all.x, ...all.y] as uPlot.AlignedData;
    overviewRange = [buffer.tStart, Math.max(buffer.tEnd, buffer.tStart + 1e-6)];
    requestAnimationFrame(placeRegion);
  }

  let lastVersion = -1;
  $effect(() => {
    if (!visible) return;
    const timer = setInterval(() => {
      if (recording.version !== lastVersion || !follow) {
        lastVersion = recording.version;
        redraw();
      }
    }, REDRAW_MS);
    return () => clearInterval(timer);
  });

  $effect(() => {
    void windowWidth;
    void follow;
    redraw();
  });

  function setupOverview(u: uPlot) {
    overview = u;
    region = document.createElement("div");
    region.className = "stream-region";
    region.innerHTML = '<div class="edge left"></div><div class="edge right"></div>';
    u.over.appendChild(region);
    let mode: "move" | "left" | "right" | null = null;
    let startX = 0;
    let startWindow: [number, number] = [0, 0];

    const toTime = (px: number) => u.posToVal(px, "x");
    u.over.addEventListener("pointerdown", (event: PointerEvent) => {
      const w = currentWindow();
      if (!w) return;
      const target = event.target as HTMLElement;
      if (target.classList.contains("left")) mode = "left";
      else if (target.classList.contains("right")) mode = "right";
      else if (target === region) mode = "move";
      else {
        // click outside the window: centre the window there
        const t = toTime(event.offsetX);
        follow = false;
        windowEnd = t + windowWidth / 2;
        mode = "move";
      }
      startX = event.clientX;
      startWindow = currentWindow() ?? w;
      follow = false;
      u.over.setPointerCapture(event.pointerId);
      event.preventDefault();
    });
    u.over.addEventListener("pointermove", (event: PointerEvent) => {
      if (!mode) return;
      const dt = toTime(event.clientX - u.over.getBoundingClientRect().left) - toTime(startX - u.over.getBoundingClientRect().left);
      if (mode === "move") {
        windowEnd = startWindow[1] + dt;
      } else if (mode === "left") {
        windowWidth = Math.max(MIN_WINDOW, startWindow[1] - (startWindow[0] + dt));
        windowEnd = startWindow[1];
      } else {
        windowEnd = startWindow[1] + dt;
        windowWidth = Math.max(MIN_WINDOW, windowEnd - startWindow[0]);
      }
      redraw();
    });
    const end = (event: PointerEvent) => {
      if (!mode) return;
      mode = null;
      u.over.releasePointerCapture(event.pointerId);
      const buffer = recording.buffer;
      if (buffer && windowEnd >= buffer.tEnd && app.stream?.running) follow = true;
    };
    u.over.addEventListener("pointerup", end);
    u.over.addEventListener("pointercancel", end);
    placeRegion();
  }

  function setupDetail(u: uPlot) {
    u.over.addEventListener("wheel", (event: WheelEvent) => {
      event.preventDefault();
      const w = currentWindow();
      if (!w) return;
      const factor = event.deltaY > 0 ? 1.25 : 0.8;
      const anchor = u.posToVal(event.offsetX, "x");
      const width = Math.max(MIN_WINDOW, windowWidth * factor);
      if (follow) {
        windowWidth = width;
      } else {
        const ratio = (anchor - w[0]) / (w[1] - w[0]);
        windowWidth = width;
        windowEnd = anchor + (1 - ratio) * width;
      }
      redraw();
    }, { passive: false });
  }

  function zoomTo(min: number, max: number) {
    if (max - min < MIN_WINDOW) return;
    follow = false;
    windowWidth = max - min;
    windowEnd = max;
    redraw();
  }

  async function clearRecording() {
    recording.buffer?.clear();
    recording.version++;
    detailData = [[]];
    overviewData = [[]];
  }

  const series = $derived<SeriesSpec[]>((recording.buffer?.channels ?? app.stream?.channels ?? []).map((name, i) => ({
    label: name, color: channelColor(i), show: !hidden[name],
  })));
  const running = $derived(!!app.stream?.running);
  const supported = $derived(!!app.status?.connected && !!app.status?.streaming);
  // the buffer is a plain object: recording.version tells when it changed
  const duration = $derived.by(() => {
    void recording.version;
    const b = recording.buffer;
    return b ? b.tEnd - b.tStart : 0;
  });
  const recorded = $derived.by(() => {
    void recording.version;
    return recording.buffer?.length ?? 0;
  });

  function fmt(seconds: number) {
    if (seconds < 1e-3) return `${+(seconds * 1e6).toPrecision(3)} µs`;
    if (seconds < 1) return `${+(seconds * 1e3).toPrecision(3)} ms`;
    if (seconds < 120) return `${+seconds.toPrecision(3)} s`;
    return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
  }
</script>

<div class="layout col">
  <div class="toolbar row">
    <h2>Stream</h2>
    <div class="chips row">
      {#each channels as c, i (c.name + c.sfr)}
        <span class="chip" style:--c={channelColor(i)}>
          <button class="ghost toggle" class:off={hidden[c.name]} onclick={() => (hidden[c.name] = !hidden[c.name])} title="Show / hide">
            <span class="sw"></span><span class="mono">{c.name}</span></button>
          {#if !running}<button class="ghost small icon" onclick={() => channels.splice(i, 1)} title="Remove"><Icon name="x" size={12} /></button>{/if}
        </span>
      {/each}
      {#if !running && channels.length < MAX_CHANNELS}
        <button class="small" onclick={addChannels}><Icon name="plus" size={14} /> Channel</button>
      {/if}
    </div>
    <span class="grow"></span>
    <label class="row dim small" title="Stream every n-th X2Cscope_Update() call">Sample factor
      <input type="number" min="1" bind:value={sampleTime} disabled={running} style="width:70px" /></label>
    <label class="row dim small" title="The device raises the sample factor while samples are lost">
      <label class="switch"><input type="checkbox" bind:checked={auto} disabled={running} /><span></span></label> auto</label>
    {#if running}
      <button class="primary" onclick={stop}><Icon name="stop" /> Stop</button>
    {:else}
      <button class="primary" onclick={start} disabled={!supported || !channels.length}
        title={supported ? "" : "Needs a connection to firmware with scope streaming"}><Icon name="play" /> Start</button>
    {/if}
  </div>

  {#if app.status?.connected && !app.status.streaming}
    <div class="notice"><Icon name="info" /> This firmware does not support scope streaming (it needs an X2Cscope library with
      <span class="mono">X2Cscope_EnableStreaming()</span>). Use the Scope view for triggered captures.</div>
  {/if}

  <div class="card detail">
    {#if recorded}
      <Plot {series} data={detailData} xRange={detailRange} onready={setupDetail} onselect={zoomTo} syncKey="" />
    {:else}
      <div class="empty"><Icon name="stream" size={32} /><div>Choose up to 8 variables and press <b>Start</b>.</div>
        <div>Samples arrive continuously; the overview below keeps the whole recording.</div></div>
    {/if}
  </div>

  <div class="row controls">
    <button class="small" class:active={follow} onclick={() => { follow = !follow; if (!follow && recording.buffer) windowEnd = recording.buffer.tEnd; }}
      title="Follow the newest samples"><Icon name="follow" size={14} /> Follow</button>
    <label class="row dim small">Window
      <select bind:value={windowWidth}>
        {#each WINDOWS as w (w)}<option value={w}>{fmt(w)}</option>{/each}
        {#if !WINDOWS.includes(windowWidth)}<option value={windowWidth}>{fmt(windowWidth)}</option>{/if}
      </select></label>
    <span class="dim small">Drag the window in the overview, wheel on the plot zooms, drag on the plot selects a range.</span>
    <span class="grow"></span>
    <label class="row dim small">Keep
      <select bind:value={limit}>{#each LIMITS as l (l)}<option value={l}>{fmt(l)}</option>{/each}</select></label>
    <button class="small" onclick={clearRecording} disabled={running || !recorded}>Clear</button>
    <button class="small" onclick={exportCsv} disabled={!app.stream?.recorded}><Icon name="download" size={14} /> CSV</button>
  </div>

  <div class="card overview">
    {#if recorded}
      <Plot {series} data={overviewData} xRange={overviewRange} legend={false} compact cursor={false} onready={setupOverview} />
    {/if}
  </div>

  <div class="row status dim">
    <span class="badge" class:ok={running}><span class="dot"></span>{running ? "streaming" : app.stream?.stop_reason ?? "stopped"}</span>
    {#if app.stream}
      <span>{Math.round(app.stream.rate)} samples/s</span>
      <span>sample factor {app.stream.stream_sample_time}{app.stream.auto_stream_sample_time ? " (auto)" : ""}</span>
      <span>{recorded.toLocaleString()} samples · {fmt(duration)}</span>
      {#if app.stream.lost}<span class="warn">lost {app.stream.lost.toLocaleString()}</span>{/if}
    {/if}
  </div>
</div>

<style>
  .layout {
    height: 100%;
    min-height: 520px;
    padding: 14px;
    gap: 8px;
  }

  .toolbar {
    flex-wrap: wrap;
    gap: 10px;
  }

  .chips {
    flex-wrap: wrap;
    gap: 6px;
  }

  .chip {
    display: inline-flex;
    align-items: center;
    border: 1px solid var(--border);
    border-radius: 14px;
    padding-right: 2px;
    background: var(--bg-elev);
  }

  .chip .toggle {
    height: 26px;
    padding: 0 8px;
    gap: 6px;
  }

  .chip .sw {
    width: 10px;
    height: 10px;
    border-radius: 3px;
    background: var(--c);
  }

  .chip .off {
    opacity: 0.4;
  }

  .small {
    font-size: 12.5px;
  }

  .notice {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border-radius: 6px;
    background: color-mix(in srgb, var(--warn) 12%, transparent);
    color: var(--warn);
  }

  .detail {
    flex: 3;
    min-height: 0;
    padding: 10px 10px 4px;
  }

  .overview {
    flex: 1;
    min-height: 90px;
    max-height: 200px;
    padding: 4px 10px;
  }

  .controls {
    gap: 10px;
  }

  .status {
    gap: 14px;
    font-size: 12.5px;
  }

  .warn {
    color: var(--warn);
  }

  @media (max-width: 760px) {
    .layout {
      padding: 8px;
      height: auto;
    }

    .detail {
      flex: none;
      height: 50vh;
    }

    .overview {
      flex: none;
      height: 110px;
    }

    .controls,
    .status {
      flex-wrap: wrap;
      gap: 8px;
    }

    .controls > .dim:not(label) {
      display: none;
    }
  }

  :global(.stream-region) {
    position: absolute;
    top: 0;
    bottom: 0;
    background: rgba(88, 166, 255, 0.16);
    border: 1px solid rgba(88, 166, 255, 0.8);
    border-radius: 3px;
    cursor: grab;
  }

  :global(.stream-region .edge) {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 8px;
    cursor: ew-resize;
  }

  :global(.stream-region .edge.left) {
    left: -4px;
  }

  :global(.stream-region .edge.right) {
    right: -4px;
  }
</style>
