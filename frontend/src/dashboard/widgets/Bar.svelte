<script lang="ts">
  // Horizontal or vertical bar between minimum and maximum; zero line for ranges across 0.
  import { formatNumber, level, levelColor } from "../registry";

  let { value, minimum, maximum, unit, props }: {
    value: unknown; minimum: number; maximum: number; unit: string; props: Record<string, any>;
  } = $props();

  const vertical = $derived(props.orientation === "vertical");
  const span = $derived(maximum - minimum || 1);
  const clamp = (v: number) => Math.max(0, Math.min(1, (v - minimum) / span));
  const zero = $derived(clamp(Math.max(minimum, Math.min(maximum, 0))));
  const pos = $derived(typeof value === "number" ? clamp(value) : zero);
  const start = $derived(Math.min(zero, pos));
  const size = $derived(Math.abs(pos - zero));
  const color = $derived(levelColor(level(value, props), props.color || "var(--accent)"));
</script>

<div class="wrap" class:vertical>
  <div class="track">
    <div class="fill" style:background={color}
      style:left={vertical ? null : `${start * 100}%`} style:width={vertical ? null : `${size * 100}%`}
      style:bottom={vertical ? `${start * 100}%` : null} style:height={vertical ? `${size * 100}%` : null}></div>
    {#if zero > 0 && zero < 1}<div class="zero" style:left={vertical ? null : `${zero * 100}%`} style:bottom={vertical ? `${zero * 100}%` : null}></div>{/if}
  </div>
  <div class="labels dim">
    <span>{formatNumber(minimum, null)}</span>
    <span class="val">{props.show_value === false ? "" : `${formatNumber(value, props.decimals)} ${unit}`}</span>
    <span>{formatNumber(maximum, null)}</span>
  </div>
</div>

<style>
  .wrap {
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 6px;
    min-height: 0;
  }

  .track {
    position: relative;
    height: 22px;
    border-radius: 6px;
    background: var(--border);
    overflow: hidden;
  }

  .fill {
    position: absolute;
    top: 0;
    bottom: 0;
    transition: background 0.2s;
  }

  .zero {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 2px;
    background: var(--text-dim);
  }

  .labels {
    display: flex;
    justify-content: space-between;
    font-size: 11px;
  }

  .val {
    color: var(--text);
    font-weight: 600;
    font-size: 15px;
    font-variant-numeric: tabular-nums;
  }

  .vertical {
    flex-direction: row;
    align-items: stretch;
  }

  .vertical .track {
    height: auto;
    width: 26px;
  }

  .vertical .fill {
    top: auto;
    left: 0;
    right: 0;
  }

  .vertical .zero {
    top: auto;
    left: 0;
    right: 0;
    width: auto;
    height: 2px;
  }

  .vertical .labels {
    flex-direction: column-reverse;
  }
</style>
