<script lang="ts" module>
  export type ToolName = "cursors" | "measure" | "fft" | "xy" | "step";

  export interface ToolChannel {
    name: string;
    color: string;
    t: ArrayLike<number>;
    v: ArrayLike<number | null>;
  }
</script>

<script lang="ts">
  // Analysis below the scope plot, on the visible range: cursors A/B, measurements, FFT with harmonics
  // and THD, X-Y plot, step response. Everything is computed here from the data the plot shows.
  import type uPlot from "uplot";
  import { eng, harmonics, measure, spectrum, stepResponse, type WindowName } from "../lib/analysis";
  import Icon from "./Icon.svelte";
  import Plot from "./Plot.svelte";

  let { channels, dt, cursors, tool = $bindable(null), onclearcursors, ranged = false }: {
    /** Data per channel (already scaled): between the cursors, else the visible range. */
    channels: ToolChannel[];
    /** The data is the range between cursor A and B. */
    ranged?: boolean;
    /** Sample spacing (s) for the FFT; capture: exact, roll: average. */
    dt: number;
    cursors: [number | null, number | null];
    tool: ToolName | null;
    onclearcursors: () => void;
  } = $props();

  const TOOLS: [ToolName, string, string][] = [
    ["cursors", "Cursors", "Click the plot to place cursor A, then B: values, Δt, 1/Δt, ΔY"],
    ["measure", "Measure", "Min, max, peak-to-peak, mean, RMS, AC RMS (ripple), frequency, duty of the visible range"],
    ["fft", "FFT", "Spectrum of the visible range, harmonics and THD"],
    ["xy", "XY", "One channel against another (e.g. alpha/beta currents)"],
    ["step", "Step", "Step response: rise time, overshoot, settling time"],
  ];

  /** Extra hints of the tools, shown after the description at the bottom. */
  const FOOTNOTES: Partial<Record<ToolName, string>> = {
    cursors: "a third click moves the nearer cursor; Measure, FFT, XY and Step then use the range A–B",
    fft: "flat top gives exact amplitudes",
    step: "place A before the step and B after it has settled",
  };

  const samples = $derived(channels[0]?.v.length ?? 0);
  const span = $derived.by(() => {
    const t = channels[0]?.t;
    return t && t.length > 1 ? t[t.length - 1] - t[0] : 0;
  });

  // ---------------------------------------------------------------- cursors

  function valueAt(c: ToolChannel, x: number): number | null {
    const t = c.t;
    if (!t.length) return null;
    let lo = 0, hi = t.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (t[mid] < x) lo = mid + 1;
      else hi = mid;
    }
    const i = lo > 0 && Math.abs(t[lo - 1] - x) < Math.abs(t[lo] - x) ? lo - 1 : lo;
    return c.v[i] as number | null;
  }

  const a = $derived(cursors[0]);
  const b = $derived(cursors[1]);
  const delta = $derived(a !== null && b !== null ? b - a : null);

  // ---------------------------------------------------------------- measure

  const measurements = $derived(tool === "measure" ? channels.map((c) => ({ c, m: measure(c.t, c.v) })) : []);

  // ---------------------------------------------------------------- FFT

  let fftChannel = $state(0);
  let fftWindow = $state<WindowName>("hann");
  let fftDb = $state(true);
  let fftMaxHz = $state(0);           // 0: up to Nyquist
  let fftOrders = $state(20);
  const fftData = $derived.by(() => {
    if (tool !== "fft") return null;
    const c = channels[Math.min(fftChannel, channels.length - 1)];
    if (!c) return null;
    const s = spectrum(c.v, dt, fftWindow);
    if (!s) return null;
    const h = harmonics(s, fftOrders);
    let last = s.f.length;
    if (fftMaxHz > 0) last = Math.max(2, Math.min(last, Math.ceil(fftMaxHz / s.df) + 1));
    const f = Array.from(s.f.subarray(1, last));
    const amp = Array.from(s.amp.subarray(1, last)).map((x) => (fftDb ? 20 * Math.log10(Math.max(x, 1e-12)) : x));
    return { c, s, h, plot: [f, amp] as uPlot.AlignedData };
  });

  // ---------------------------------------------------------------- XY

  let xyX = $state(0);
  let xyY = $state(1);
  let xyEqual = $state(true);
  const xyData = $derived.by(() => {
    if (tool !== "xy" || channels.length < 2) return null;
    const cx = channels[Math.min(xyX, channels.length - 1)];
    const cy = channels[Math.min(xyY, channels.length - 1)];
    const n = Math.min(cx.v.length, cy.v.length);
    const pts: [number, number][] = [];
    for (let i = 0; i < n; i++) {
      const x = cx.v[i], y = cy.v[i];
      if (x !== null && y !== null && Number.isFinite(x) && Number.isFinite(y)) pts.push([x, y]);
    }
    return { cx, cy, pts };
  });
  let xyCanvas: HTMLCanvasElement | undefined = $state();
  let xyBox: HTMLDivElement | undefined = $state();

  $effect(() => {
    const d = xyData;
    if (!d || !xyCanvas || !xyBox) return;
    const w = xyBox.clientWidth, h = xyBox.clientHeight;
    const dpr = window.devicePixelRatio || 1;
    xyCanvas.width = w * dpr;
    xyCanvas.height = h * dpr;
    const ctx = xyCanvas.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!d.pts.length) return;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const [x, y] of d.pts) {
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    }
    const PAD = 30;
    if (x1 === x0) { x0 -= 1; x1 += 1; }
    if (y1 === y0) { y0 -= 1; y1 += 1; }
    let sx = (w - 2 * PAD) / (x1 - x0), sy = (h - 2 * PAD) / (y1 - y0);
    if (xyEqual) sx = sy = Math.min(sx, sy);
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    const px = (x: number) => w / 2 + (x - cx) * sx;
    const py = (y: number) => h / 2 - (y - cy) * sy;
    const css = getComputedStyle(document.documentElement);
    ctx.strokeStyle = css.getPropertyValue("--grid").trim();
    ctx.beginPath();
    ctx.moveTo(px(0), 0); ctx.lineTo(px(0), h);
    ctx.moveTo(0, py(0)); ctx.lineTo(w, py(0));
    ctx.stroke();
    ctx.strokeStyle = d.cy.color;
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    d.pts.forEach(([x, y], i) => (i ? ctx.lineTo(px(x), py(y)) : ctx.moveTo(px(x), py(y))));
    ctx.stroke();
    ctx.fillStyle = css.getPropertyValue("--axis").trim();
    ctx.font = "11px system-ui";
    ctx.fillText(`${d.cx.name}: ${eng(x0)} … ${eng(x1)}`, 6, h - 6);
    ctx.fillText(`${d.cy.name}: ${eng(y0)} … ${eng(y1)}`, 6, 14);
  });

  // ---------------------------------------------------------------- step response

  let stepChannel = $state(0);
  let stepBand = $state(2);
  const step = $derived.by(() => {
    if (tool !== "step") return null;
    const c = channels[Math.min(stepChannel, channels.length - 1)];
    return c ? { c, r: stepResponse(c.t, c.v, stepBand) } : null;
  });
</script>

<div class="tools">
  <div class="row tabs">
    {#each TOOLS as [id, label, title] (id)}
      <button class="small" class:on={tool === id} onclick={() => (tool = tool === id ? null : id)} {title}>{label}</button>
    {/each}
    {#if tool}<button class="ghost small icon" onclick={() => (tool = null)} title="Close"><Icon name="x" size={13} /></button>{/if}
  </div>

  {#if tool === "cursors"}
    <table class="grid">
      <thead><tr><th>Channel</th><th class="num">A {a === null ? "" : eng(a, "s")}</th><th class="num">B {b === null ? "" : eng(b, "s")}</th>
        <th class="num">ΔY</th></tr></thead>
      <tbody>
        {#each channels as c (c.name)}
          {@const va = a === null ? null : valueAt(c, a)}
          {@const vb = b === null ? null : valueAt(c, b)}
          <tr><td><span class="sw" style:background={c.color}></span><span class="mono">{c.name}</span></td>
            <td class="num">{va === null ? "–" : eng(va)}</td><td class="num">{vb === null ? "–" : eng(vb)}</td>
            <td class="num">{va === null || vb === null ? "–" : eng(vb - va)}</td></tr>
        {/each}
      </tbody>
    </table>
    {#if delta !== null}
      <div class="row facts"><span>Δt <b>{eng(Math.abs(delta), "s")}</b></span><span>1/Δt <b>{delta ? eng(1 / Math.abs(delta), "Hz") : "–"}</b></span></div>
    {/if}
  {:else if tool === "measure"}
    <table class="grid">
      <thead><tr><th>Channel</th><th class="num">min</th><th class="num">max</th><th class="num">p-p</th><th class="num">mean</th>
        <th class="num">RMS</th><th class="num" title="RMS without the mean: ripple">AC RMS</th><th class="num">freq</th>
        <th class="num">duty</th></tr></thead>
      <tbody>
        {#each measurements as { c, m } (c.name)}
          <tr><td><span class="sw" style:background={c.color}></span><span class="mono">{c.name}</span></td>
            <td class="num">{eng(m.min)}</td><td class="num">{eng(m.max)}</td><td class="num">{eng(m.pp)}</td>
            <td class="num">{eng(m.mean)}</td><td class="num">{eng(m.rms)}</td><td class="num">{eng(m.acRms)}</td>
            <td class="num">{eng(m.frequency, "Hz")}</td><td class="num">{Number.isFinite(m.duty) ? `${(100 * m.duty).toFixed(1)} %` : "–"}</td></tr>
        {/each}
      </tbody>
    </table>
  {:else if tool === "fft"}
    <div class="row opts">
      <label class="row">Channel <select bind:value={fftChannel}>{#each channels as c, i (c.name)}<option value={i}>{c.name}</option>{/each}</select></label>
      <label class="row">Window <select bind:value={fftWindow}><option value="hann">Hann</option><option value="flattop">flat top (amplitude)</option><option value="rect">none</option></select></label>
      <label class="row"><input type="checkbox" bind:checked={fftDb} /> dB</label>
      <label class="row">up to <input type="number" min="0" step="any" bind:value={fftMaxHz} style="width:90px" placeholder="Nyquist" /> Hz</label>
      <label class="row">harmonics <input type="number" min="2" max="100" bind:value={fftOrders} style="width:60px" /></label>
    </div>
    {#if fftData}
      <div class="fft row">
        <div class="fftplot"><Plot series={[{ label: fftDb ? "dB" : "amplitude", color: fftData.c.color }]} data={fftData.plot}
          xLabel="frequency" xFormat={(v) => eng(v, "Hz", 3)} legend={false} /></div>
        <div class="harm col">
          <div class="facts"><span>f₁ <b>{eng(fftData.h.list[0]?.f ?? NaN, "Hz")}</b></span>
            <span>THD <b>{Number.isFinite(fftData.h.thd) ? `${fftData.h.thd.toFixed(2)} %` : "–"}</b></span>
            <span class="dim">Δf {eng(fftData.s.df, "Hz")}</span></div>
          <table class="grid">
            <thead><tr><th class="num">n</th><th class="num">f</th><th class="num">amplitude</th><th class="num">%</th></tr></thead>
            <tbody>
              {#each fftData.h.list.slice(0, fftOrders) as h (h.order)}
                <tr><td class="num">{h.order}</td><td class="num">{eng(h.f, "Hz")}</td><td class="num">{eng(h.amp)}</td>
                  <td class="num">{Number.isFinite(h.percent) ? h.percent.toFixed(h.percent < 10 ? 2 : 1) : "–"}</td></tr>
              {/each}
            </tbody>
          </table>
        </div>
      </div>
    {:else}
      <div class="hint dim">Not enough samples in the visible range for a spectrum.</div>
    {/if}
  {:else if tool === "xy"}
    {#if channels.length < 2}
      <div class="hint dim">The X-Y plot needs two channels.</div>
    {:else}
      <div class="row opts">
        <label class="row">X <select bind:value={xyX}>{#each channels as c, i (c.name)}<option value={i}>{c.name}</option>{/each}</select></label>
        <label class="row">Y <select bind:value={xyY}>{#each channels as c, i (c.name)}<option value={i}>{c.name}</option>{/each}</select></label>
        <label class="row"><input type="checkbox" bind:checked={xyEqual} /> same scale (a circle stays round)</label>
      </div>
      <div class="xy" bind:this={xyBox}><canvas bind:this={xyCanvas}></canvas></div>
    {/if}
  {:else if tool === "step"}
    <div class="row opts">
      <label class="row">Channel <select bind:value={stepChannel}>{#each channels as c, i (c.name)}<option value={i}>{c.name}</option>{/each}</select></label>
      <label class="row">settled within ± <input type="number" min="0.1" max="20" step="0.5" bind:value={stepBand} style="width:60px" /> %</label>
    </div>
    {#if step?.r}
      <div class="row facts">
        <span>initial <b>{eng(step.r.initial)}</b></span><span>final <b>{eng(step.r.final)}</b></span>
        <span>rise 10–90 % <b>{eng(step.r.riseTime, "s")}</b></span><span>overshoot <b>{step.r.overshoot.toFixed(1)} %</b></span>
        <span>settling <b>{eng(step.r.settlingTime, "s")}</b></span>
      </div>
    {:else}
      <div class="hint dim">No step found: zoom to a range with one step (before and after it settled).</div>
    {/if}
  {/if}

  <!-- what the tool does, at the bottom of every tool -->
  {#if tool}
    <div class="row hint dim footer">
      {#if tool !== "cursors"}
        <!-- the range analysed: between the cursors, or what the plot shows -->
        <span class="range" class:on={ranged}>{ranged ? "A–B" : "visible range"}: {eng(span, "s")}, {samples} samples</span>
      {/if}
      <span class="grow">{TOOLS.find(([id]) => id === tool)?.[2]}{FOOTNOTES[tool] ? ` · ${FOOTNOTES[tool]}` : ""}
        {#if tool !== "cursors"} · click the plot to set cursors A and B for the range{/if}</span>
      <button class="ghost small" onclick={onclearcursors} disabled={a === null && b === null}
        title="Remove the cursors (the tools use the visible range again)">Clear cursors</button>
    </div>
  {/if}
</div>

<style>
  .tools {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 12.5px;
  }

  .tabs {
    gap: 4px;
  }

  .tabs .on {
    border-color: var(--accent);
    background: var(--accent-soft);
  }

  .small {
    height: 26px;
    font-size: 12px;
  }

  .opts {
    gap: 12px;
    flex-wrap: wrap;
  }

  .opts select,
  .opts input[type="number"] {
    height: 26px;
  }

  table.grid {
    border-collapse: collapse;
    width: 100%;
  }

  table.grid th,
  table.grid td {
    padding: 2px 8px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    white-space: nowrap;
  }

  table.grid th {
    font-weight: 500;
    color: var(--text-dim);
  }

  .num {
    font-variant-numeric: tabular-nums;
    text-align: right !important;
  }

  .sw {
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 2px;
    margin-right: 6px;
  }

  .facts {
    gap: 16px;
    flex-wrap: wrap;
  }

  .footer {
    padding-top: 4px;
    border-top: 1px solid var(--border);
    gap: 10px;
  }

  .range {
    white-space: nowrap;
    padding: 1px 6px;
    border-radius: 4px;
    border: 1px solid var(--border);
  }

  .range.on {
    color: var(--text);
    border-color: #f59e0b;
  }

  .hint {
    font-size: 12px;
    gap: 8px;
  }

  .fft {
    gap: 12px;
    align-items: stretch;
    height: 240px;
  }

  .fftplot {
    flex: 2;
    min-width: 0;
  }

  .harm {
    flex: 1;
    min-width: 220px;
    overflow: auto;
    gap: 4px;
  }

  .xy {
    position: relative;
    height: 260px;
  }

  .xy canvas {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }
</style>
