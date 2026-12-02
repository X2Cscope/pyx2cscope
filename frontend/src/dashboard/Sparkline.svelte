<script lang="ts">
  // Small live trend of the last values of a widget.
  let { values, color = "var(--info)", height = 32 }: { values: number[]; color?: string; height?: number } = $props();

  const path = $derived.by(() => {
    if (values.length < 2) return "";
    let min = Infinity;
    let max = -Infinity;
    for (const v of values) {
      if (v < min) min = v;
      if (v > max) max = v;
    }
    const span = max - min || 1;
    const step = 100 / (values.length - 1);
    return values.map((v, i) => `${i ? "L" : "M"}${(i * step).toFixed(2)},${(height - 2 - ((v - min) / span) * (height - 4)).toFixed(2)}`).join("");
  });
</script>

<svg class="spark" viewBox="0 0 100 {height}" preserveAspectRatio="none" style:height="{height}px">
  {#if path}<path d={path} fill="none" stroke={color} stroke-width="1.5" vector-effect="non-scaling-stroke" />{/if}
</svg>

<style>
  .spark {
    width: 100%;
    display: block;
    opacity: 0.9;
  }
</style>
