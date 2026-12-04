<script lang="ts">
  // Several variables over time (dashboard poll rate); the newest value is at the right edge.
  import type uPlot from "uplot";
  import Plot, { type SeriesSpec } from "../../components/Plot.svelte";
  import { channelColor } from "../../lib/colors";
  import { valueKey } from "../../lib/state.svelte";
  import type { WidgetVar } from "../../lib/types";
  import { historyTick, since } from "../history.svelte";
  import { propNumber } from "../registry";

  let { vars, props }: { vars: WidgetVar[]; props: Record<string, any> } = $props();

  const span = $derived(Math.max(1, propNumber(props, "timespan_s") ?? 30));
  const series = $derived<SeriesSpec[]>(vars.map((v, i) => ({ label: v.label || v.name, color: v.color || channelColor(i) })));
  const yMin = $derived(propNumber(props, "y_min"));
  const yMax = $derived(propNumber(props, "y_max"));
  const yRange = $derived<[number, number] | null>(yMin !== null && yMax !== null && yMax > yMin ? [yMin, yMax] : null);

  const data = $derived.by<uPlot.AlignedData>(() => {
    void historyTick.n;
    const now = Date.now() / 1000;
    const buffers = vars.map((v) => since(valueKey(v.name, v.sfr), now - span));
    // the variables are read in the same poll: join them on the time of the first one
    const base = buffers.reduce((a, b) => (b.t.length > a.t.length ? b : a), { t: [] as number[], v: [] as number[] });
    const x = base.t.map((t) => t - now);
    const ys = buffers.map((b) => {
      const at = new Map(b.t.map((t, i) => [t, b.v[i]]));
      return base.t.map((t) => at.get(t) ?? null);
    });
    return [x, ...ys] as uPlot.AlignedData;
  });
</script>

{#if vars.length}
  <Plot {series} {data} xRange={[-span, 0]} {yRange} legend={vars.length > 1} />
{:else}
  <div class="dim empty">Choose the variables in the settings.</div>
{/if}

<style>
  .empty {
    height: 100%;
    display: grid;
    place-items: center;
    font-size: 12px;
  }
</style>
