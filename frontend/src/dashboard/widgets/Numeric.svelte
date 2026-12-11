<script lang="ts">
  // Large numeric readout with unit; the colour follows the warning and critical limits.
  import { formatNumber, level, levelColor, propNumber } from "../registry";

  let { value, unit, props }: { value: unknown; unit: string; props: Record<string, any> } = $props();

  const lvl = $derived(level(value, props));
  const size = $derived(propNumber(props, "size") ?? 36);
  const color = $derived(lvl === "normal" ? (props.text_color || null) : levelColor(lvl));
  const lcd = $derived(props.style === "lcd");
</script>

<div class="numeric" class:lcd class:alarm={lvl !== "normal"}>
  <span class="val" style:font-size="{size}px" style:color={lcd && lvl === "normal" ? null : color}>
    {formatNumber(value, props.decimals)}</span>
  {#if unit}<span class="unit" style:font-size="{Math.max(10, size * 0.4)}px">{unit}</span>{/if}
</div>

<style>
  .numeric {
    height: 100%;
    display: flex;
    align-items: baseline;
    justify-content: center;
    align-content: center;
    flex-wrap: wrap;
    gap: 6px;
    min-height: 0;
  }

  .val {
    font-weight: 650;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    line-height: 1.1;
    transition: color 0.2s;
  }

  .unit {
    color: var(--text-dim);
  }

  .lcd {
    align-items: center;
    border-radius: 6px;
    background: #0d1a10;
    padding: 4px 10px;
  }

  .lcd .val {
    font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
    color: #5dff8a;
    letter-spacing: 0.06em;
    text-shadow: 0 0 6px rgba(93, 255, 138, 0.55);
  }

  .lcd .unit {
    color: #8fd3a2;
  }
</style>
