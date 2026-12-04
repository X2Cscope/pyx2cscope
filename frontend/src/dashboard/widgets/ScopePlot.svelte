<script lang="ts">
  // The latest scope capture: all channels or the ones chosen in the settings, in the scope's colours.
  import type uPlot from "uplot";
  import Icon from "../../components/Icon.svelte";
  import Plot, { type SeriesSpec } from "../../components/Plot.svelte";
  import { channelColor } from "../../lib/colors";
  import { app } from "../../lib/state.svelte";

  let { props }: { props: Record<string, any> } = $props();

  const wanted = $derived<string[]>(Array.isArray(props.channels) ? props.channels : []);
  const names = $derived(Object.keys(app.capture?.channels ?? {}).filter((n) => !wanted.length || wanted.includes(n)));
  const series = $derived<SeriesSpec[]>(names.map((name) => {
    const index = app.scope?.config.channels.findIndex((c) => c.name === name) ?? -1;
    const channel = index >= 0 ? app.scope!.config.channels[index] : null;
    return { label: name, color: channel?.color || channelColor(Math.max(0, index)), show: channel?.visible ?? true };
  }));
  const data = $derived.by<uPlot.AlignedData>(() => {
    const capture = app.capture;
    if (!capture) return [[]];
    const x = Array.from({ length: capture.samples }, (_, i) => capture.t0 + i * capture.dt);
    return [x, ...names.map((n) => capture.channels[n])] as uPlot.AlignedData;
  });
</script>

{#if names.length}
  <Plot {series} {data} />
{:else}
  <div class="empty dim"><Icon name="scope" size={22} />
    <div>{app.capture ? "None of the chosen channels is in the capture." : "No capture yet: start the scope."}</div></div>
{/if}

<style>
  .empty {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 6px;
    font-size: 12px;
    text-align: center;
  }
</style>
