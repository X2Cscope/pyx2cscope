<script lang="ts">
  // Scope view: Single and Run capture the scope buffer (with trigger), Roll streams the same channels
  // continuously and keeps a recording with a timeline (overview below, drag the window to look back).
  // On the plot: drag to zoom (time, or a box), wheel zooms in time, double-click resets; click places
  // cursors. Tools below: cursors, measurements, FFT, XY, step response. Math channels and reference
  // lines are drawn with the channels. Export: CSV or MATLAB (.m), all data or the visible range.
  import type uPlot from "uplot";
  import Icon from "../components/Icon.svelte";
  import Plot, { type SeriesSpec } from "../components/Plot.svelte";
  import ScopeTools, { type ToolChannel, type ToolName } from "../components/ScopeTools.svelte";
  import { MATH_OPS, mathChannel, type MathOp } from "../lib/analysis";
  import { api, errorText } from "../lib/api";
  import { channelColor } from "../lib/colors";
  import { pickFile } from "../lib/files.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { recording, setMaxSeconds } from "../lib/streamstore.svelte";
  import { app, toast } from "../lib/state.svelte";
  import type { ScopeConfig } from "../lib/types";

  let { visible }: { visible: boolean } = $props();

  const MAX_CHANNELS = 8;
  const ROLL_WINDOWS = [0.01, 0.05, 0.1, 0.5, 1, 2, 5, 10, 30, 60, 300];
  const KEEP = [60, 300, 600, 1800, 3600];
  // trigger delay in samples, as in the earlier pyX2Cscope GUI: -50 … +50 in steps of 10
  const TRIGGER_DELAYS = [-50, -40, -30, -20, -10, 0, 10, 20, 30, 40, 50];
  const REDRAW_MS = 40;
  const MIN_WINDOW = 1e-5;
  const DETAIL_POINTS = 2400;
  const WHEEL_ZOOM = 1.25;
  const MATH_COLORS = ["#e879f9", "#facc15", "#2dd4bf"];
  const LINE_COLOR = "#a3a3a3";
  const LINES_KEY = "pyx2cscope-scope-lines";
  const MATH_KEY = "pyx2cscope-scope-math";

  let config = $state<ScopeConfig>({ channels: [], trigger: { enabled: false, channel: "", level: 0, edge: "rising", delay: 0 },
    sample_time: 1, roll_window_s: 2, roll_keep_s: 600, auto_sample_time: true });
  let synced = "";
  let mode = $state<"capture" | "roll">("capture");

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
    mode = "capture";
    resetZoom();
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

  async function startRoll() {
    const channels = config.channels.map((c) => ({ name: c.name, sfr: c.sfr }));
    if (!channels.length) return toast("Add channels first", "error");
    mode = "roll";
    follow = true;
    resetZoom();
    try {
      clearTimeout(saveTimer);
      await api.put("/api/scope/config", $state.snapshot(config));
      await api.post("/api/stream/start", { channels, stream_sample_time: config.sample_time,
        auto_stream_sample_time: config.auto_sample_time });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function stopRoll() {
    await api.post("/api/stream/stop").catch((e) => toast(errorText(e), "error"));
  }

  const running = $derived(app.scope?.state !== "idle" && !!app.scope);
  const rolling = $derived(!!app.stream?.running);
  const connected = $derived(!!app.status?.connected);
  const ready = $derived(connected && config.channels.length > 0);
  const canStream = $derived(!connected || !!app.status?.streaming);

  // the plot shows what runs; otherwise what ran last (also when started in another window)
  $effect(() => {
    if (rolling) mode = "roll";
    else if (running) mode = "capture";
  });

  $effect(() => setMaxSeconds(config.roll_keep_s));

  // ---------------------------------------------------------------- zoom (both modes)

  let zoomX = $state<[number, number] | null>(null);
  let zoomY = $state<[number, number] | null>(null);

  function resetZoom() {
    zoomX = null;
    zoomY = null;
  }

  function onzoom(x: [number, number], y: [number, number] | null) {
    if (x[1] - x[0] < MIN_WINDOW) return;
    if (mode === "roll") {
      follow = false;
      windowWidth = x[1] - x[0];
      windowEnd = x[1];
      zoomY = y;
      redrawRoll();
    } else {
      zoomX = x;
      zoomY = y;
    }
  }

  function wheel(event: WheelEvent, u: uPlot) {
    event.preventDefault();
    const min = u.scales.x.min!, max = u.scales.x.max!;
    const anchor = u.posToVal(event.offsetX, "x");
    if (event.shiftKey) {
      const shift = (max - min) * 0.1 * Math.sign(event.deltaY || event.deltaX);
      onzoom([min + shift, max + shift], zoomY);
      return;
    }
    const f = event.deltaY > 0 ? WHEEL_ZOOM : 1 / WHEEL_ZOOM;
    const lo = anchor - (anchor - min) * f, hi = anchor + (max - anchor) * f;
    if (mode === "roll" && follow) {
      windowWidth = Math.max(MIN_WINDOW, windowWidth * f);
      redrawRoll();
    } else onzoom([lo, hi], zoomY);
  }

  function setupPlot(u: uPlot) {
    u.over.addEventListener("wheel", (e) => wheel(e, u), { passive: false });
    u.over.addEventListener("dblclick", () => {
      resetZoom();
      if (mode === "roll") {
        windowWidth = config.roll_window_s;
        follow = rolling;
        redrawRoll();
      }
    });
  }

  // ---------------------------------------------------------------- cursors

  let cursors = $state<[number | null, number | null]>([null, null]);
  let tool = $state<ToolName | null>(null);

  // a click places the cursors while a tool is open; with A and B set, the tools measure between them
  function clickX(x: number) {
    if (!tool) return;
    const [a, b] = cursors;
    if (a === null) cursors = [x, null];
    else if (b === null) cursors = [a, x];
    else cursors = Math.abs(x - a) < Math.abs(x - b) ? [x, b] : [a, x];
  }

  const markers = $derived(tool
    ? [cursors[0] !== null ? { x: cursors[0], label: "A", color: "#f59e0b" } : null,
       cursors[1] !== null ? { x: cursors[1], label: "B", color: "#38bdf8" } : null].filter((m) => m !== null)
    : []);

  // ---------------------------------------------------------------- reference lines

  interface RefLine { y: number; label: string; color?: string }
  let lines = $state<RefLine[]>(JSON.parse(localStorage.getItem(LINES_KEY) || "[]"));
  $effect(() => localStorage.setItem(LINES_KEY, JSON.stringify(lines)));
  const hlines = $derived(lines.map((l) => ({ y: l.y, label: l.label || String(l.y), color: l.color || LINE_COLOR })));

  // the trigger event of a triggered capture: a vertical line at time 0 (the capture's time axis starts at
  // -delay·dt); the label tells edge, level and source of that capture's trigger
  // at time 0 (delay 0) the trigger is the first sample and the line is not needed
  const vlines = $derived(mode === "capture" && app.capture?.triggered && app.capture.t0 < 0 ? [{
    x: 0, color: "#f59e0b",
    label: `T ${config.trigger.edge === "rising" ? "↗" : "↘"} ${config.trigger.level} (${config.trigger.channel})`,
  }] : []);

  // ---------------------------------------------------------------- math channels

  interface MathDef { op: MathOp; a: string; b: string; n: number; on: boolean; color?: string }
  let maths = $state<MathDef[]>(JSON.parse(localStorage.getItem(MATH_KEY) || "[]"));
  $effect(() => localStorage.setItem(MATH_KEY, JSON.stringify(maths)));

  function mathLabel(m: MathDef) {
    const name = MATH_OPS.find(([op]) => op === m.op)?.[1] ?? m.op;
    return m.op === "avg" ? `avg${m.n}(${m.a})` : name.replace(/\(.*\)/, "").replace("A", m.a).replace("B", m.b).trim();
  }

  // ---------------------------------------------------------------- data of the plot

  function colorOf(index: number) {
    return config.channels[index]?.color || channelColor(index);
  }

  function setColor(index: number, color: string) {
    config.channels[index].color = color;
    save();
  }

  function scaleOf(name: string) {
    const c = config.channels.find((ch) => ch.name === name);
    return c ? { gain: c.gain, offset: c.offset } : { gain: 1, offset: 0 };
  }

  /** Base channels as drawn: names, colours, x and scaled y (capture: full; roll: the window). */
  let rollX = $state<number[]>([]);
  let rollY = $state<(number | null)[][]>([]);
  let rollNames = $state<string[]>([]);

  const base = $derived.by(() => {
    if (mode === "capture") {
      const capture = app.capture;
      if (!capture) return null;
      const names = Object.keys(capture.channels);
      const x = Array.from({ length: capture.samples }, (_, i) => capture.t0 + i * capture.dt);
      return { names, x, y: names.map((n) => capture.channels[n] as (number | null)[]), dt: capture.dt };
    }
    if (!rollNames.length) return null;
    const dt = rollX.length > 1 ? (rollX[rollX.length - 1] - rollX[0]) / (rollX.length - 1) : 0;
    return { names: rollNames, x: rollX, y: rollY, dt };
  });

  const mathTraces = $derived.by(() => {
    if (!base) return [];
    return maths.map((m, i) => ({ m, i })).filter(({ m }) => m.on).map(({ m, i }) => {
      const ia = base.names.indexOf(m.a);
      const ib = base.names.indexOf(m.b);
      if (ia < 0 || (m.op !== "avg" && ib < 0)) return null;
      return { name: mathLabel(m), color: m.color || MATH_COLORS[i % MATH_COLORS.length],
        y: mathChannel(m.op, base.y[ia], m.op === "avg" ? null : base.y[ib], Math.max(1, m.n)) };
    }).filter((t) => t !== null);
  });

  const series = $derived<SeriesSpec[]>([
    ...(base?.names ?? []).map((name, i) => {
      const index = config.channels.findIndex((c) => c.name === name);
      return { label: name, color: index >= 0 ? colorOf(index) : channelColor(i), show: index >= 0 ? config.channels[index].visible : true };
    }),
    ...mathTraces.map((t) => ({ label: t.name, color: t.color })),
  ]);

  const plotData = $derived<uPlot.AlignedData>(base ? [base.x, ...base.y, ...mathTraces.map((t) => t.y)] as uPlot.AlignedData : [[]]);

  /** Legend click in the plot: store it in the channel, so the next capture keeps it. */
  function toggleFromLegend(index: number, show: boolean) {
    const name = series[index]?.label;
    const channel = config.channels.find((c) => c.name === name);
    if (!channel || channel.visible === show) return;
    channel.visible = show;
    save();
  }

  /** Range the tools analyse: between the cursors A and B when both are set, else the visible range. */
  const cursorRange = $derived<[number, number] | null>(cursors[0] !== null && cursors[1] !== null
    ? [Math.min(cursors[0], cursors[1]), Math.max(cursors[0], cursors[1])] : null);

  /** Data for the tools (cursor range or visible range; hidden channels left out). */
  const toolChannels = $derived.by<ToolChannel[]>(() => {
    if (!base) return [];
    const x = base.x;
    const visibleRange: [number, number] = mode === "roll" ? [x[0] ?? 0, x[x.length - 1] ?? 0]
      : (zoomX ?? [x[0] ?? 0, x[x.length - 1] ?? 0]);
    const [x0, x1] = cursorRange ?? visibleRange;
    let i0 = 0, i1 = x.length;
    while (i0 < x.length && x[i0] < x0) i0++;
    while (i1 > i0 && x[i1 - 1] > x1) i1--;
    const t = x.slice(i0, i1);
    const out: ToolChannel[] = [];
    base.names.forEach((name, i) => {
      if (!series[i]?.show && series[i]?.show !== undefined) return;
      out.push({ name, color: series[i].color, t, v: base.y[i].slice(i0, i1) });
    });
    mathTraces.forEach((m) => out.push({ name: m.name, color: m.color, t, v: m.y.slice(i0, i1) }));
    return out;
  });

  // ---------------------------------------------------------------- roll: window over the recording

  let follow = $state(true);
  let windowWidth = $state(2);
  let windowEnd = $state(0);
  let overviewData = $state<uPlot.AlignedData>([[]]);
  let overviewRange = $state<[number, number] | null>(null);
  let rollRange = $state<[number, number] | null>(null);
  let overview: uPlot | null = null;
  let region: HTMLDivElement | null = null;

  $effect(() => {
    // the configured window (session, other window) while following
    if (follow) windowWidth = config.roll_window_s;
  });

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

  function redrawRoll() {
    const buffer = recording.buffer;
    if (!buffer || !buffer.length) {
      rollNames = buffer?.channels ?? [];
      return;
    }
    const w = currentWindow();
    if (!w) return;
    const detail = buffer.window(w[0], w[1], DETAIL_POINTS);
    rollNames = buffer.channels;
    rollX = detail.x;
    rollY = detail.y.map((ys, i) => {
      const { gain, offset } = scaleOf(buffer.channels[i]);
      return ys.map((v) => (v === null ? null : v * gain + offset));
    });
    rollRange = w;
    const all = buffer.overview(1600);
    overviewData = [all.x, ...all.y.map((ys, i) => {
      const { gain, offset } = scaleOf(buffer.channels[i]);
      return ys.map((v) => (v === null ? null : v * gain + offset));
    })] as uPlot.AlignedData;
    overviewRange = [buffer.tStart, Math.max(buffer.tEnd, buffer.tStart + 1e-6)];
    requestAnimationFrame(placeRegion);
  }

  let lastVersion = -1;
  $effect(() => {
    if (mode !== "roll" || !visible) return;
    const timer = setInterval(() => {
      if (recording.version !== lastVersion || !follow) {
        lastVersion = recording.version;
        redrawRoll();
      }
    }, REDRAW_MS);
    return () => clearInterval(timer);
  });

  $effect(() => {
    void windowWidth;
    void follow;
    if (mode === "roll") redrawRoll();
  });

  function setupOverview(u: uPlot) {
    overview = u;
    region = document.createElement("div");
    region.className = "roll-region";
    region.innerHTML = '<div class="edge left"></div><div class="edge right"></div>';
    u.over.appendChild(region);
    let drag: "move" | "left" | "right" | null = null;
    let startX = 0;
    let startWindow: [number, number] = [0, 0];
    const toTime = (px: number) => u.posToVal(px, "x");
    u.over.addEventListener("pointerdown", (event: PointerEvent) => {
      const w = currentWindow();
      if (!w) return;
      const target = event.target as HTMLElement;
      if (target.classList.contains("left")) drag = "left";
      else if (target.classList.contains("right")) drag = "right";
      else if (target === region) drag = "move";
      else {
        follow = false;
        windowEnd = toTime(event.offsetX) + windowWidth / 2;
        drag = "move";
      }
      startX = event.clientX;
      startWindow = currentWindow() ?? w;
      follow = false;
      u.over.setPointerCapture(event.pointerId);
      event.preventDefault();
    });
    u.over.addEventListener("pointermove", (event: PointerEvent) => {
      if (!drag) return;
      const left = u.over.getBoundingClientRect().left;
      const dt = toTime(event.clientX - left) - toTime(startX - left);
      if (drag === "move") windowEnd = startWindow[1] + dt;
      else if (drag === "left") {
        windowWidth = Math.max(MIN_WINDOW, startWindow[1] - (startWindow[0] + dt));
        windowEnd = startWindow[1];
      } else {
        windowEnd = startWindow[1] + dt;
        windowWidth = Math.max(MIN_WINDOW, windowEnd - startWindow[0]);
      }
      redrawRoll();
    });
    const end = (event: PointerEvent) => {
      if (!drag) return;
      drag = null;
      u.over.releasePointerCapture(event.pointerId);
      const buffer = recording.buffer;
      if (buffer && windowEnd >= buffer.tEnd && rolling) follow = true;
    };
    u.over.addEventListener("pointerup", end);
    u.over.addEventListener("pointercancel", end);
    placeRegion();
  }

  function goLive() {
    follow = true;
    windowWidth = config.roll_window_s;
    zoomY = null;
    redrawRoll();
  }

  function clearRecording() {
    recording.buffer?.clear();
    recording.version++;
    overviewData = [[]];
    redrawRoll();
  }

  const recorded = $derived.by(() => {
    void recording.version;
    return recording.buffer?.length ?? 0;
  });
  const recordedSeconds = $derived.by(() => {
    void recording.version;
    const b = recording.buffer;
    return b && b.length ? b.tEnd - b.tStart : 0;
  });

  // ---------------------------------------------------------------- export

  let exportOpen = $state(false);

  async function exportData(format: "csv" | "m", visibleOnly: boolean) {
    exportOpen = false;
    const ext = format === "m" ? ".m" : ".csv";
    const stem = mode === "roll" ? "roll" : "capture";
    const path = await pickFile("save", format === "m" ? "matlab" : "csv", { title: `Save as ${format === "m" ? "MATLAB script" : "CSV"}`,
      filename: `${stem}${visibleOnly ? "_view" : ""}${ext}` });
    if (!path) return;
    const target = path.toLowerCase().endsWith(ext) ? path : path + ext;
    const range = visibleOnly ? (mode === "roll" ? rollRange : (zoomX ?? null)) : null;
    try {
      const result = await api.post(mode === "roll" ? "/api/stream/export" : "/api/scope/export",
        { path: target, format, t0: range?.[0] ?? null, t1: range?.[1] ?? null });
      toast(`Saved ${result.samples} samples to ${result.path}`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  const canExport = $derived(mode === "roll" ? !!app.stream?.recorded || recorded > 0 : !!app.capture);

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
    if (seconds < 1e-3) return `${+(seconds * 1e6).toPrecision(3)} µs`;
    if (seconds < 1) return `${+(seconds * 1e3).toPrecision(3)} ms`;
    if (seconds < 120) return `${+seconds.toPrecision(3)} s`;
    return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
  }

  const duration = $derived(app.capture ? app.capture.samples * app.capture.dt : 0);
  const zoomed = $derived(!!zoomX || !!zoomY || (mode === "roll" && !follow));
  const channelNames = $derived(config.channels.map((c) => c.name));
</script>

<div class="layout" bind:this={layout}>
  <aside class="panel col" style:width="{panelWidth}px">
    <!-- run controls first and sticky: always reachable, also in the Workspace and on short screens.
         The scope captures or streams: each button starts its mode and stops the other one. -->
    <div class="controls">
      <div class="row runbar">
        <button class="grow" onclick={() => start(true)} disabled={!ready || (running && !rolling)}
          title="Single: one capture (with the trigger, if on)"><Icon name="single" /> Single</button>
        {#if running && !rolling}
          <button class="grow primary" onclick={stop} title="Stop the captures"><Icon name="stop" /> Stop</button>
        {:else}
          <button class="grow" class:primary={mode === "capture"} onclick={() => start(false)} disabled={!ready}
            title="Run: capture again and again (with the trigger, if on)"><Icon name="play" /> Run</button>
        {/if}
        {#if rolling}
          <button class="grow primary" onclick={stopRoll} title="Stop rolling (the recording stays)"><Icon name="stop" /> Stop</button>
        {:else}
          <button class="grow" class:primary={mode === "roll"} onclick={startRoll} disabled={!ready || !canStream}
            title={canStream ? "Roll: the channels continuously, with a recording to look back (scope streaming, no trigger)"
              : "Roll needs firmware with scope streaming (X2CSCOPE_STREAMING 1 in X2Cscope.c)"}>
            <Icon name="stream" /> Roll</button>
        {/if}
      </div>
    </div>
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
            <button class="ghost small icon danger" onclick={() => removeChannel(i)} disabled={rolling}
              title={rolling ? "Stop rolling to change the channels" : "Remove"}><Icon name="x" size={13} /></button>
          </div>
          <div class="row gain">
            <label class="row dim">gain<input type="number" step="any" bind:value={channel.gain} onchange={save} /></label>
            <label class="row dim">offset<input type="number" step="any" bind:value={channel.offset} onchange={save} /></label>
          </div>
        </div>
      {/each}
      <button onclick={addChannels} disabled={config.channels.length >= MAX_CHANNELS || rolling}
        title={rolling ? "Stop rolling to change the channels" : ""}><Icon name="plus" /> Add channels</button>
    </div>

    <h3>Sampling</h3>
    {#if rolling}
      <label class="field" title="Sample factor in effect; with auto it follows what the link carries">
        Sample factor (in effect)
        <input type="number" value={app.stream?.stream_sample_time ?? config.sample_time} readonly class="live" />
      </label>
    {:else}
      <label class="field" title="Single / Run: store every n-th sample. Roll: start value">
        Sample factor (every n-th sample)
        <input type="number" min="1" step="1" bind:value={config.sample_time} onchange={save} />
      </label>
    {/if}
    <label class="row dim small" class:unavailable={!canStream}
      title={canStream ? "Roll: raise the sample factor while the link loses samples, lower it when there is room again"
        : "Roll needs firmware with scope streaming (X2CSCOPE_STREAMING 1 in X2Cscope.c)"}>
      <label class="switch"><input type="checkbox" bind:checked={config.auto_sample_time} onchange={save}
        disabled={rolling || !canStream} /><span></span></label>
      Roll: automatic sample factor</label>


    <!-- the trigger is used by Single and Run; Roll runs without it -->
    <div class="trigger col">
      <div class="row"><h3 class="grow">Trigger <span class="dim small">Single / Run</span></h3>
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
        <label class="field" title="Positive: that many samples before the trigger are kept (pre-trigger); negative: the capture starts that many samples after it">
          Delay (samples)
          <select bind:value={config.trigger.delay} onchange={save} disabled={!config.trigger.enabled}>
            {#each TRIGGER_DELAYS as d (d)}<option value={d}>{d > 0 ? `+${d}` : d}</option>{/each}
            {#if !TRIGGER_DELAYS.includes(config.trigger.delay)}<option value={config.trigger.delay}>{config.trigger.delay}</option>{/if}
          </select>
        </label>
      </div>
    </div>

    <!-- analysis extras, apart from the scope setup above -->
    <hr class="split" />
    <h3>Math <span class="dim small">computed traces</span></h3>
    <div class="col maths">
      {#each maths as m, i (i)}
        <div class="row math">
          <input type="color" class="swatch" value={m.color || MATH_COLORS[i % MATH_COLORS.length]} oninput={(e) => (m.color = e.currentTarget.value)}
            title="Trace colour" aria-label="Trace colour" />
          <input type="checkbox" bind:checked={m.on} title="Show" />
          <select bind:value={m.op}>{#each MATH_OPS as [op, label] (op)}<option value={op}>{label}</option>{/each}</select>
          <button class="ghost small icon danger" onclick={() => maths.splice(i, 1)} title="Remove"><Icon name="x" size={12} /></button>
        </div>
        <div class="row math sub">
          <label class="row dim">A <select bind:value={m.a}>{#each channelNames as n (n)}<option value={n}>{n}</option>{/each}</select></label>
          {#if m.op === "avg"}
            <label class="row dim">n <input type="number" min="1" max="10000" bind:value={m.n} style="width:64px" /></label>
          {:else}
            <label class="row dim">B <select bind:value={m.b}>{#each channelNames as n (n)}<option value={n}>{n}</option>{/each}</select></label>
          {/if}
        </div>
      {/each}
      <button class="small" onclick={() => maths.push({ op: "sub", a: channelNames[0] ?? "", b: channelNames[1] ?? channelNames[0] ?? "", n: 10, on: true })}
        disabled={!channelNames.length || maths.length >= MATH_COLORS.length}><Icon name="plus" size={13} /> Math trace</button>
    </div>

    <h3>Reference lines</h3>
    <div class="col maths">
      {#each lines as l, i (i)}
        <div class="row math">
          <input type="color" class="swatch" value={l.color || LINE_COLOR} oninput={(e) => (l.color = e.currentTarget.value)}
            title="Line colour" aria-label="Line colour" />
          <input type="number" step="any" bind:value={l.y} style="width:90px" title="Value (scaled units of the plot)" />
          <input class="grow labelin" bind:value={l.label} placeholder="label, e.g. current limit" />
          <button class="ghost small icon danger" onclick={() => lines.splice(i, 1)} title="Remove"><Icon name="x" size={12} /></button>
        </div>
      {/each}
      <button class="small" onclick={() => lines.push({ y: 0, label: "" })}><Icon name="plus" size={13} /> Line</button>
      <span class="dim small">Horizontal lines in the scaled units of the plot.</span>
    </div>
  </aside>
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="divider" onpointerdown={resizeStart} onpointermove={resizeMove} onpointerup={resizeEnd}
    ondblclick={() => { panelWidth = DEFAULT_PANEL_PX; localStorage.setItem(PANEL_KEY, String(panelWidth)); }}
    title="Drag to resize, double-click for the default width"></div>

  <section class="main col">
    <div class="row plotbar">
      {#if mode === "roll"}
        <button class="small" class:active={follow} onclick={goLive} disabled={!recorded} title="Follow the newest samples">
          <Icon name="follow" size={14} /> Live</button>
        <label class="row dim small">Window
          <select bind:value={config.roll_window_s} onchange={() => { save(); goLive(); }}>
            {#each ROLL_WINDOWS as w (w)}<option value={w}>{fmt(w)}</option>{/each}
            {#if !ROLL_WINDOWS.includes(config.roll_window_s)}<option value={config.roll_window_s}>{fmt(config.roll_window_s)}</option>{/if}
          </select></label>
        <label class="row dim small">Keep
          <select bind:value={config.roll_keep_s} onchange={save}>{#each KEEP as k (k)}<option value={k}>{fmt(k)}</option>{/each}</select></label>
        <button class="small" onclick={clearRecording} disabled={rolling || !recorded}>Clear</button>
      {/if}
      <button class="small" onclick={() => { resetZoom(); if (mode === "roll") goLive(); }} disabled={!zoomed}
        title="Back to the whole capture / the live window (or double-click the plot)"><Icon name="refresh" size={14} /> Reset zoom</button>
      <span class="dim small hintline">Drag: zoom · wheel: zoom time · Shift+wheel: move · double-click: reset</span>
      <span class="grow"></span>
      <div class="exportwrap">
        <button class="small" onclick={() => (exportOpen = !exportOpen)} disabled={!canExport}><Icon name="download" size={14} /> Export</button>
        {#if exportOpen}
          <div class="menu">
            <button class="ghost" onclick={() => exportData("csv", false)}>CSV, all data</button>
            <button class="ghost" onclick={() => exportData("csv", true)} disabled={!zoomed && mode === "capture"}>CSV, visible range</button>
            <button class="ghost" onclick={() => exportData("m", false)}>MATLAB (.m), all data</button>
            <button class="ghost" onclick={() => exportData("m", true)} disabled={!zoomed && mode === "capture"}>MATLAB (.m), visible range</button>
          </div>
        {/if}
      </div>
    </div>

    <div class="plotcard card">
      {#if base}
        <Plot {series} data={plotData} xRange={mode === "roll" ? rollRange : zoomX} yRange={zoomY} onzoom={onzoom}
          onclickx={clickX} {markers} {hlines} {vlines} onready={setupPlot} ontoggle={toggleFromLegend} />
      {:else if mode === "capture"}
        <div class="empty"><Icon name="scope" size={32} /><div>No capture yet.</div>
          <div>Add channels, then <b>Single</b> for one capture, <b>Run</b> for continuous captures or <b>Roll</b> to stream them.</div></div>
      {:else}
        <div class="empty"><Icon name="stream" size={32} /><div>Roll streams the scope channels continuously and keeps the recording.</div>
          <div>It needs firmware built with <span class="mono">X2CSCOPE_STREAMING 1</span> in X2Cscope.c.</div></div>
      {/if}
    </div>

    {#if mode === "roll" && recorded}
      <div class="card overview">
        <Plot series={series.slice(0, rollNames.length)} data={overviewData} xRange={overviewRange} legend={false} compact cursor={false}
          onready={setupOverview} />
      </div>
    {/if}

    {#if base}
      <div class="card toolcard">
        <ScopeTools channels={toolChannels} dt={base.dt} {cursors} bind:tool ranged={!!cursorRange}
          onclearcursors={() => (cursors = [null, null])} />
      </div>
    {/if}

    <div class="row status dim">
      {#if mode === "capture"}
        <span class="badge" class:ok={running}><span class="dot"></span>{app.scope?.state ?? "idle"}</span>
        {#if app.capture}
          <span>{app.capture.samples} samples</span><span>Δt {fmt(app.capture.dt)}</span><span>length {fmt(duration)}</span>
          <span>capture #{app.capture.capture}</span>
        {/if}
      {:else}
        <span class="badge" class:ok={rolling}><span class="dot"></span>{rolling ? "streaming" : app.stream?.stop_reason ?? "stopped"}</span>
        {#if app.stream}
          <span>{Math.round(app.stream.rate)} samples/s</span>
          <span>sample factor {app.stream.stream_sample_time}{app.stream.auto_stream_sample_time ? " (auto)" : ""}</span>
          <span>{recorded.toLocaleString()} samples · {fmt(recordedSeconds)}</span>
          {#if app.stream.lost}<span class="warn">lost {app.stream.lost.toLocaleString()}</span>{/if}
        {/if}
      {/if}
    </div>
  </section>
</div>

<style>
  .unavailable {
    opacity: 0.5;
  }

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

  .runbar {
    gap: 6px;
  }

  .runbar button {
    min-width: 0;
    padding: 0 6px;
  }

  .trigger {
    gap: 10px;
  }

  .channels,
  .maths {
    gap: 6px;
  }

  .math {
    gap: 6px;
  }

  .math select {
    min-width: 0;
    flex: 1;
    height: 26px;
  }

  .math.sub {
    margin: -2px 0 4px 22px;
    font-size: 12px;
  }

  /* A and B share the width: each label shrinks, its list fills it (long names are cut, not overflowing) */
  .math.sub > label {
    flex: 1;
    min-width: 0;
    gap: 4px;
  }

  .math.sub select {
    width: 100%;
  }

  .math .labelin {
    min-width: 0;
    height: 26px;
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

  .main {
    flex: 1;
    min-width: 0;
    padding: 14px;
    gap: 8px;
  }

  .plotbar {
    gap: 8px;
    flex-wrap: wrap;
  }

  .plotbar .small {
    height: 28px;
  }

  .plotbar {
    align-items: center;
  }

  /* the help text sits on the middle line of the 28 px buttons */
  .hintline {
    font-size: 11.5px;
    line-height: 28px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }

  .plotcard {
    flex: 1;
    min-height: 220px;
    padding: 10px 10px 4px;
  }

  .overview {
    flex: none;
    height: 110px;
    padding: 4px 10px;
  }

  .toolcard {
    flex: none;
    max-height: 45%;
    overflow: auto;
    padding: 8px 10px;
  }

  .exportwrap {
    position: relative;
  }

  .menu {
    position: absolute;
    right: 0;
    top: 32px;
    z-index: 5;
    display: flex;
    flex-direction: column;
    min-width: 220px;
    padding: 4px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--bg-elev);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.3);
  }

  .menu button {
    justify-content: flex-start;
  }

  .status {
    gap: 14px;
    font-size: 12.5px;
  }

  .small {
    font-size: 12px;
  }

  .active {
    border-color: var(--accent);
    background: var(--accent-soft);
  }

  .warn {
    color: var(--warn);
  }

  .split {
    border: 0;
    border-top: 1px solid var(--border);
    margin: 6px -14px 0;
  }

  input.live {
    background: transparent;
    border-style: dashed;
    font-variant-numeric: tabular-nums;
    cursor: default;
  }

  :global(.roll-region) {
    position: absolute;
    top: 0;
    bottom: 0;
    background: rgba(88, 166, 255, 0.16);
    border: 1px solid rgba(88, 166, 255, 0.8);
    border-radius: 3px;
    cursor: grab;
  }

  :global(.roll-region .edge) {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 8px;
    cursor: ew-resize;
  }

  :global(.roll-region .edge.left) {
    left: -4px;
  }

  :global(.roll-region .edge.right) {
    right: -4px;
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

    .hintline {
      display: none;
    }

    .status {
      flex-wrap: wrap;
      gap: 8px;
    }
  }
</style>
