<script lang="ts">
  // Arc meter without needle: the value arc grows from the start and turns amber/red at the limits.
  import { formatNumber, level, levelColor, niceTicks, propNumber } from "../registry";

  let { value, minimum, maximum, unit, props }: {
    value: unknown; minimum: number; maximum: number; unit: string; props: Record<string, any>;
  } = $props();

  const semi = $derived(props.style === "semi");
  const START = $derived(semi ? 180 : 135);       // degrees, clockwise from the x axis (SVG: y down)
  const SWEEP = $derived(semi ? 180 : 270);
  const R = 80;
  const CX = 100;
  const CY = $derived(semi ? 100 : 100);
  const span = $derived(maximum - minimum || 1);
  const fraction = $derived(typeof value === "number" ? Math.max(0, Math.min(1, (value - minimum) / span)) : 0);
  const lvl = $derived(level(value, props));
  const color = $derived(levelColor(lvl, props.color || "var(--accent)"));
  const ticks = $derived(niceTicks(minimum, maximum, Math.max(0, propNumber(props, "ticks") ?? 5)));

  function point(angle: number, r: number) {
    const a = (angle * Math.PI) / 180;
    return [CX + r * Math.cos(a), CY + r * Math.sin(a)];
  }

  function arc(from: number, to: number, r = R) {
    if (to - from < 0.01) return "";
    const [x1, y1] = point(from, r);
    const [x2, y2] = point(to, r);
    return `M${x1.toFixed(2)},${y1.toFixed(2)} A${r},${r} 0 ${to - from > 180 ? 1 : 0} 1 ${x2.toFixed(2)},${y2.toFixed(2)}`;
  }

  // zone marks on the track (thin coloured segments at the limits)
  const zones = $derived.by(() => {
    const out: { from: number; to: number; color: string }[] = [];
    const at = (v: number) => START + SWEEP * Math.max(0, Math.min(1, (v - minimum) / span));
    const wh = propNumber(props, "warn_high"), ch = propNumber(props, "crit_high");
    const wl = propNumber(props, "warn_low"), cl = propNumber(props, "crit_low");
    if (wh !== null) out.push({ from: at(wh), to: at(ch ?? maximum), color: "var(--warn)" });
    if (ch !== null) out.push({ from: at(ch), to: at(maximum), color: "var(--err)" });
    if (wl !== null) out.push({ from: at(cl ?? minimum), to: at(wl), color: "var(--warn)" });
    if (cl !== null) out.push({ from: at(minimum), to: at(cl), color: "var(--err)" });
    return out;
  });
</script>

<svg viewBox={semi ? "0 0 200 122" : "0 0 200 180"} class="gauge" preserveAspectRatio="xMidYMid meet">
  <path d={arc(START, START + SWEEP)} class="track" />
  {#each zones as z, i (i)}<path d={arc(z.from, z.to, R + 13)} class="zone" style:stroke={z.color} />{/each}
  <path d={arc(START, START + SWEEP * fraction)} class="value" style:stroke={color} />
  <!-- scale: short marks inside the track; numbers only at both ends (all of them with "label every tick") -->
  {#each ticks as t (t)}
    {@const a = START + SWEEP * ((t - minimum) / span)}
    {@const [x1, y1] = point(a, R - 9)}
    {@const [x2, y2] = point(a, R - 15)}
    <line {x1} {y1} {x2} {y2} class="mark" />
    {#if props.tick_labels}
      {@const [x, y] = point(a, R - 25)}
      <text {x} y={y + 3} class="tick" text-anchor="middle">{formatNumber(t, null)}</text>
    {/if}
  {/each}
  {#if !props.tick_labels}
    {@const [x0, y0] = point(START, R)}
    {@const [x1, y1] = point(START + SWEEP, R)}
    <text x={x0} y={y0 + (semi ? 14 : 18)} class="tick" text-anchor="middle">{formatNumber(minimum, null)}</text>
    <text x={x1} y={y1 + (semi ? 14 : 18)} class="tick" text-anchor="middle">{formatNumber(maximum, null)}</text>
  {/if}
  <text x={CX} y={semi ? CY - 14 : CY + 6} class="val" text-anchor="middle" style:fill={lvl === "normal" ? null : color}>
    {formatNumber(value, props.decimals)}</text>
  {#if unit}<text x={CX} y={semi ? CY + 2 : CY + 26} class="unit" text-anchor="middle">{unit}</text>{/if}
</svg>

<style>
  .gauge {
    width: 100%;
    height: 100%;
    min-height: 0;
  }

  path {
    fill: none;
    stroke-linecap: round;
  }

  .track {
    stroke: var(--border);
    stroke-width: 14;
  }

  .value {
    stroke-width: 14;
    transition: stroke 0.2s;
  }

  .zone {
    stroke-width: 3;
    stroke-linecap: butt;
    opacity: 0.85;
  }

  .mark {
    stroke: var(--text-dim);
    stroke-width: 1.5;
    opacity: 0.6;
  }

  .tick {
    fill: var(--text-dim);
    font-size: 10px;
  }

  .val {
    fill: currentColor;
    font-size: 30px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
  }

  .unit {
    fill: var(--text-dim);
    font-size: 13px;
  }
</style>
