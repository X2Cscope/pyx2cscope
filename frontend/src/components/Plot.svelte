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

  let {
    series, data, xRange = null, yRange = null, legend = true, xLabel = "time", syncKey = "", cursor = true,
    onready, onselect, ontoggle, compact = false,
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
    onselect?: (min: number, max: number) => void;
    /** A series was shown or hidden with a click in the legend (index into `series`). */
    ontoggle?: (index: number, show: boolean) => void;
    compact?: boolean;
  } = $props();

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
    return {
      width,
      height,
      legend: { show: legend && !compact },
      cursor: {
        show: cursor,
        drag: { x: !!onselect, y: false, setScale: false },
        sync: syncKey ? { key: syncKey } : undefined,
        points: { size: 6 },
      },
      select: { show: !!onselect, left: 0, top: 0, width: 0, height: 0 },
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
          font: "11px system-ui", values: (_u, ticks) => ticks.map(xLabel === "time" ? formatTime : (v) => String(v)) },
        { stroke: axis, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid }, size: compact ? 44 : 56,
          font: "11px system-ui" },
      ],
      series: [
        { label: xLabel, value: (_u, v) => (v == null ? "–" : xLabel === "time" ? formatTime(v) : String(v)) },
        ...series.map((s) => ({ label: s.label, stroke: s.color, width: 1.5, show: s.show ?? true, spanGaps: false,
          points: { show: false }, value: (_u: uPlot, v: number | null) => (v == null ? "–" : String(+v.toPrecision(6))) })),
      ],
      hooks: {
        setSeries: [
          (u, index, opts) => {
            if (applying || index == null || index < 1 || opts?.show === undefined) return;
            ontoggle?.(index - 1, u.series[index].show ?? true);
          },
        ],
        setSelect: [
          (u) => {
            if (!onselect || u.select.width < 3) return;
            const min = u.posToVal(u.select.left, "x");
            const max = u.posToVal(u.select.left + u.select.width, "x");
            u.setSelect({ left: 0, top: 0, width: 0, height: 0 }, false);
            onselect(min, max);
          },
        ],
      },
    };
  }

  function size() {
    const rect = container.getBoundingClientRect();
    const legendHeight = plot?.root.querySelector(".u-legend")?.getBoundingClientRect().height ?? (legend && !compact ? 28 : 0);
    return { width: Math.max(100, Math.floor(rect.width)), height: Math.max(60, Math.floor(rect.height - legendHeight)) };
  }

  function create() {
    plot?.destroy();
    const { width, height } = size();
    plot = new uPlot(options(width, height), data, container);
    specKey = JSON.stringify(series.map((s) => [s.label, s.color])) + String(legend);
    appliedShow = series.map((s) => s.show ?? true);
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

<div class="plot" bind:this={container}></div>

<style>
  .plot {
    width: 100%;
    height: 100%;
    min-height: 0;
    overflow: hidden;
  }

  .plot :global(.u-legend) {
    text-align: left;
    padding: 2px 0 0 50px;
  }

  .plot :global(.u-legend .u-series) {
    padding: 0 8px 0 0;
  }

  .plot :global(.u-legend th) {
    font-weight: 500;
    white-space: nowrap;
  }

  /* fixed width: values changing under the cursor must not rewrap the legend and resize the plot */
  .plot :global(.u-legend .u-value) {
    display: inline-block;
    min-width: 11ch;
    text-align: left;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }

  .plot :global(.u-legend .u-series > *) {
    cursor: pointer;
  }
</style>
