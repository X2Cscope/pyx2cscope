<script lang="ts" module>
  export interface SeriesSpec {
    label: string;
    color: string;
    show?: boolean;
  }

  export function formatTime(value: number): string {
    const abs = Math.abs(value);
    if (abs === 0) return "0";
    if (abs < 1e-3) return `${+(value * 1e6).toPrecision(4)} µs`;
    if (abs < 1) return `${+(value * 1e3).toPrecision(4)} ms`;
    return `${+value.toPrecision(5)} s`;
  }
</script>

<script lang="ts">
  // uPlot wrapper: fills its container, keeps the theme colours, and updates data without re-creating the chart.
  import { onDestroy, onMount } from "svelte";
  import uPlot from "uplot";
  import "uplot/dist/uPlot.min.css";
  import { shortNames } from "../lib/shortnames";

  let {
    series, data, xRange = null, yRange = null, legend = true, xLabel = "time", syncKey = "", cursor = true,
    onready, onselect, ontoggle, compact = false, onzoom, onclickx, markers = [], hlines = [], vlines = [], xFormat,
  }: {
    series: SeriesSpec[];
    data: uPlot.AlignedData;
    xRange?: [number, number] | null;
    yRange?: [number, number] | null;
    legend?: boolean;
    xLabel?: string;
    syncKey?: string;
    cursor?: boolean;
    onready?: (u: uPlot) => void;
    /** Drag selection in x (used when onzoom is not given). */
    onselect?: (min: number, max: number) => void;
    /** A series was shown or hidden with a click in the legend (index into `series`). */
    ontoggle?: (index: number, show: boolean) => void;
    compact?: boolean;
    /** Zoom by dragging: a box (x and y), or only x for a flat drag; null y keeps the y axis automatic. */
    onzoom?: (x: [number, number], y: [number, number] | null) => void;
    /** Click on the plot (not a drag): x value of the click. */
    onclickx?: (x: number) => void;
    /** Vertical lines (cursors) at x values. */
    markers?: { x: number; label: string; color: string }[];
    /** Horizontal reference lines. */
    hlines?: { y: number; label: string; color: string }[];
    /** Dashed vertical lines, e.g. the trigger event. */
    vlines?: { x: number; label: string; color: string }[];
    /** Formatting of x values (default: time). */
    xFormat?: (v: number) => string;
  } = $props();

  const FLAT_DRAG_RATIO = 0.15;   // a drag lower than this part of its width zooms only in x

  let container: HTMLDivElement;
  let plot: uPlot | null = null;
  let observer: ResizeObserver | null = null;
  let specKey = "";
  // `show` of each series as last given by the parent: a legend click is only overridden when the parent changes it
  let appliedShow: boolean[] = [];
  let applying = false;

  function css(name: string) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function options(width: number, height: number): uPlot.Options {
    const axis = css("--axis");
    const grid = css("--grid");
    const fmtX = xFormat ?? (xLabel === "time" ? formatTime : (v: number) => String(+v.toPrecision(6)));
    const selecting = !!onselect || !!onzoom;
    return {
      width,
      height,
      legend: { show: false },          // own one-line legend below (short names, values at the cursor)
      cursor: {
        show: cursor,
        drag: { x: selecting, y: !!onzoom, uni: onzoom ? 12 : undefined, setScale: false },
        sync: syncKey ? { key: syncKey } : undefined,
        points: { size: 6 },
      },
      select: { show: selecting, left: 0, top: 0, width: 0, height: 0 },
      scales: {
        x: { time: false, range: (_u, min, max) => (xRange ? xRange : [min, max]) },
        y: { range: (_u, min, max) => {
          if (yRange) return yRange;
          if (min === max) return [min - 1, max + 1];
          const pad = (max - min) * 0.06;
          return [min - pad, max + pad];
        } },
      },
      axes: [
        { stroke: axis, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, size: compact ? 28 : 34,
          font: "11px system-ui", values: (_u, ticks) => ticks.map(fmtX) },
        { stroke: axis, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, size: compact ? 44 : 56,
          font: "11px system-ui" },
      ],
      series: [
        { label: xLabel, value: (_u, v) => (v == null ? "–" : fmtX(v)) },
        ...series.map((s) => ({ label: s.label, stroke: s.color, width: 1.5, show: s.show ?? true, spanGaps: false,
          points: { show: false }, value: (_u: uPlot, v: number | null) => (v == null ? "–" : String(+v.toPrecision(6))) })),
      ],
      hooks: {
        setSeries: [
          (u, index, opts) => {
            shownNow = u.series.slice(1).map((s) => s.show ?? true);
            if (applying || index == null || index < 1 || opts?.show === undefined) return;
            ontoggle?.(index - 1, u.series[index].show ?? true);
          },
        ],
        setCursor: [(u) => (cursorIdx = u.cursor.idx ?? null)],
        setSelect: [
          (u) => {
            const sel = u.select;
            if (sel.width < 3 && sel.height < 3) return;
            const min = u.posToVal(sel.left, "x");
            const max = u.posToVal(sel.left + sel.width, "x");
            u.setSelect({ left: 0, top: 0, width: 0, height: 0 }, false);
            if (onzoom) {
              const box = sel.height > 3 && sel.height > sel.width * FLAT_DRAG_RATIO && sel.height < u.over.clientHeight - 2;
              const y: [number, number] | null = box
                ? [u.posToVal(sel.top + sel.height, "y"), u.posToVal(sel.top, "y")] : null;
              if (sel.width >= 3) onzoom([min, max], y);
              else if (y) onzoom([u.scales.x.min!, u.scales.x.max!], y);
            } else if (onselect && sel.width >= 3) onselect(min, max);
          },
        ],
        draw: [(u) => drawOverlays(u)],
      },
    };
  }

  /** Cursors and reference lines, drawn into the plot canvas. */
  function drawOverlays(u: uPlot) {
    if (!markers.length && !hlines.length && !vlines.length) return;
    const ctx = u.ctx;
    const { left, top, width, height } = u.bbox;
    const dpr = window.devicePixelRatio || 1;
    ctx.save();
    ctx.beginPath();
    ctx.rect(left, top, width, height);
    ctx.clip();
    ctx.font = `${11 * dpr}px system-ui`;
    // uPlot leaves the alignment of its last axis label (e.g. right): the labels start at their x
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";
    ctx.lineWidth = dpr;
    for (const line of hlines) {
      const y = u.valToPos(line.y, "y", true);
      if (!Number.isFinite(y)) continue;
      ctx.strokeStyle = ctx.fillStyle = line.color;
      ctx.setLineDash([6 * dpr, 4 * dpr]);
      ctx.beginPath();
      ctx.moveTo(left, y);
      ctx.lineTo(left + width, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillText(line.label, left + 4 * dpr, y - 3 * dpr);
    }
    for (const line of vlines) {
      const x = u.valToPos(line.x, "x", true);
      if (!Number.isFinite(x)) continue;
      ctx.strokeStyle = ctx.fillStyle = line.color;
      ctx.setLineDash([6 * dpr, 4 * dpr]);
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, top + height);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillText(line.label, x + 4 * dpr, top + height - 6 * dpr);
    }
    if (markers.length === 2) {
      // the range between two cursors, lightly shaded (what the tools measure)
      const xa = u.valToPos(markers[0].x, "x", true);
      const xb = u.valToPos(markers[1].x, "x", true);
      if (Number.isFinite(xa) && Number.isFinite(xb)) {
        ctx.fillStyle = "rgba(245, 158, 11, 0.08)";
        ctx.fillRect(Math.min(xa, xb), top, Math.abs(xb - xa), height);
      }
    }
    for (const m of markers) {
      const x = u.valToPos(m.x, "x", true);
      if (!Number.isFinite(x)) continue;
      ctx.strokeStyle = ctx.fillStyle = m.color;
      ctx.lineWidth = 1.5 * dpr;
      ctx.beginPath();
      ctx.moveTo(x, top);
      ctx.lineTo(x, top + height);
      ctx.stroke();
      ctx.fillText(m.label, x + 3 * dpr, top + 12 * dpr);
    }
    ctx.restore();
  }

  let downAt: { x: number; y: number } | null = null;

  function attachClick(u: uPlot) {
    // a click (no drag) places a cursor; uPlot's drag selection is used for zooming
    u.over.addEventListener("pointerdown", (e: PointerEvent) => { downAt = { x: e.clientX, y: e.clientY }; });
    u.over.addEventListener("pointerup", (e: PointerEvent) => {
      if (!downAt || !onclickx) return;
      const moved = Math.hypot(e.clientX - downAt.x, e.clientY - downAt.y);
      downAt = null;
      if (moved < 3) onclickx(u.posToVal(e.offsetX, "x"));
    });
  }

  // ---------------------------------------------------------------- legend: one line of chips
  // short names (full name in the tooltip), the value at the cursor; a click shows or hides the trace

  let cursorIdx = $state<number | null>(null);
  let shownNow = $state<boolean[]>([]);
  const showLegend = $derived(legend && !compact && series.length > 0);
  const shortLabels = $derived(shortNames(series.map((s) => s.label)));

  function legendValue(i: number): string {
    if (cursorIdx === null) return "";
    const v = data[i + 1]?.[cursorIdx];
    return v == null ? "–" : String(+(v as number).toPrecision(5));
  }

  const cursorX = $derived.by(() => {
    if (cursorIdx === null) return "";
    const v = data[0]?.[cursorIdx];
    const fmtX = xFormat ?? (xLabel === "time" ? formatTime : (x: number) => String(+x.toPrecision(6)));
    return v == null ? "" : fmtX(v as number);
  });

  function toggle(i: number) {
    if (!plot?.series[i + 1]) return;
    plot.setSeries(i + 1, { show: !(plot.series[i + 1].show ?? true) });
  }

  // the plot area is the space above the legend (flex layout): its size is the size of the chart
  // layout size (clientWidth/Height), not the drawn size: inside a scaled dashboard canvas (CSS transform)
  // the drawn size is smaller, and the chart would be scaled twice
  function size() {
    return { width: Math.max(100, Math.floor(container.clientWidth)), height: Math.max(60, Math.floor(container.clientHeight)) };
  }

  function create() {
    plot?.destroy();
    const { width, height } = size();
    plot = new uPlot(options(width, height), data, container);
    specKey = JSON.stringify(series.map((s) => [s.label, s.color])) + String(legend);
    appliedShow = series.map((s) => s.show ?? true);
    shownNow = [...appliedShow];
    attachClick(plot);
    onready?.(plot);
    const fixed = size();
    if (fixed.height !== height) plot.setSize(fixed);
  }

  onMount(() => {
    create();
    observer = new ResizeObserver(() => plot?.setSize(size()));
    observer.observe(container);
    const themeObserver = new MutationObserver(() => create());
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => themeObserver.disconnect();
  });

  onDestroy(() => {
    observer?.disconnect();
    plot?.destroy();
    plot = null;
  });

  $effect(() => {
    const key = JSON.stringify(series.map((s) => [s.label, s.color])) + String(legend);
    if (plot && key !== specKey) create();
  });

  $effect(() => {
    if (!plot) return;
    series.forEach((s, i) => {
      const shown = s.show ?? true;
      if (appliedShow[i] === shown) return;   // unchanged by the parent: keep a legend click
      appliedShow[i] = shown;
      if (plot && plot.series[i + 1] && plot.series[i + 1].show !== shown) {
        applying = true;
        plot.setSeries(i + 1, { show: shown });
        applying = false;
      }
    });
  });

  // cursors and reference lines changed: redraw (without new data)
  $effect(() => {
    void JSON.stringify(markers);
    void JSON.stringify(hlines);
    void JSON.stringify(vlines);
    plot?.redraw(false);
  });

  $effect(() => {
    void xRange;
    void yRange;
    if (plot && data && data.length === series.length + 1) {
      plot.setData(data, true);
      // the legend height is only known after the first data; keep the plot inside its container
      const wanted = size();
      if (Math.abs(wanted.height - plot.height) > 2 || Math.abs(wanted.width - plot.width) > 2) plot.setSize(wanted);
    }
  });
</script>

<div class="wrap">
  <div class="plot" bind:this={container}></div>
  {#if showLegend}
    <!-- one line; scrolls sideways when the names do not fit, so the plot height never changes -->
    <div class="legend">
      {#if cursorX}<span class="xval">{cursorX}</span>{/if}
      {#each series as s, i (s.label + i)}
        <button class="chip" class:off={shownNow[i] === false} onclick={() => toggle(i)}
          title="{s.label}{shownNow[i] === false ? ' (hidden: click to show)' : ' (click to hide)'}">
          <span class="sw" style:background={s.color}></span><span class="name">{shortLabels[i]}</span>
          {#if cursorX}<span class="val">{legendValue(i)}</span>{/if}
        </button>
      {/each}
    </div>
  {/if}
</div>

<style>
  .plot {
    width: 100%;
    height: 100%;
    min-height: 0;
    overflow: hidden;
  }

  .wrap {
    width: 100%;
    height: 100%;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  .wrap .plot {
    flex: 1;
    height: auto;
  }

  .legend {
    flex: none;
    height: 24px;
    display: flex;
    align-items: center;
    gap: 4px;
    padding-left: 50px;
    overflow-x: auto;
    overflow-y: hidden;
    white-space: nowrap;
    scrollbar-width: thin;
    font-size: 12px;
  }

  .xval {
    flex: none;
    min-width: 9ch;
    color: var(--text-dim);
    font-variant-numeric: tabular-nums;
  }

  .chip {
    flex: none;
    height: 20px;
    max-width: 220px;
    padding: 0 6px;
    gap: 5px;
    border: 0;
    background: transparent;
    font-size: 12px;
  }

  .chip:hover {
    background: var(--bg-elev2);
  }

  .chip.off {
    opacity: 0.4;
  }

  .chip.off .name {
    text-decoration: line-through;
  }

  .sw {
    flex: none;
    width: 12px;
    height: 3px;
    border-radius: 2px;
  }

  .name {
    overflow: hidden;
    text-overflow: ellipsis;
  }

  /* fixed width: values changing under the cursor must not move the other chips */
  .val {
    min-width: 7ch;
    text-align: right;
    color: var(--text-dim);
    font-variant-numeric: tabular-nums;
  }
</style>
