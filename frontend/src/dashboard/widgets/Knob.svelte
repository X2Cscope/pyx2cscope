<script lang="ts">
  // Rotary control: drag up/down (or the mouse wheel, arrow keys) to choose a value, written on release.
  import { formatNumber } from "../registry";

  let { value, minimum, maximum, step, unit, props, enabled, onwrite }: {
    value: unknown; minimum: number; maximum: number; step: number; unit: string; props: Record<string, any>;
    enabled: boolean; onwrite: (v: number) => void;
  } = $props();

  const DRAG_PX = 200;           // drag distance for the whole range
  const WHEEL_DELAY_MS = 500;    // the mouse wheel writes after this pause
  let draft = $state<number | null>(null);
  let dragging = false;
  let startY = 0;
  let startValue = 0;
  let wheelTimer: ReturnType<typeof setTimeout> | undefined;

  const span = $derived(maximum - minimum || 1);
  const shown = $derived(draft ?? (typeof value === "number" ? value : minimum));
  const fraction = $derived(Math.max(0, Math.min(1, (shown - minimum) / span)));
  const angle = $derived(135 + 270 * fraction);
  const color = $derived(props.color || "var(--accent)");

  function quantize(v: number) {
    const q = step > 0 ? Math.round((v - minimum) / step) * step + minimum : v;
    return Math.max(minimum, Math.min(maximum, +q.toPrecision(12)));
  }

  function down(event: PointerEvent) {
    if (!enabled) return;
    dragging = true;
    startY = event.clientY;
    startValue = shown;
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    event.preventDefault();
  }

  function move(event: PointerEvent) {
    if (!dragging) return;
    draft = quantize(startValue + ((startY - event.clientY) / DRAG_PX) * span);
  }

  function up() {
    if (!dragging) return;
    dragging = false;
    if (draft !== null && draft !== value) onwrite(draft);
    draft = null;
  }

  function nudge(steps: number) {
    if (!enabled) return;
    draft = quantize((draft ?? shown) + steps * (step > 0 ? step : span / 100));
    clearTimeout(wheelTimer);
    wheelTimer = setTimeout(() => {
      if (draft !== null) onwrite(draft);
      draft = null;
    }, WHEEL_DELAY_MS);
  }

  function point(a: number, r: number) {
    const rad = (a * Math.PI) / 180;
    return `${(50 + r * Math.cos(rad)).toFixed(2)},${(50 + r * Math.sin(rad)).toFixed(2)}`;
  }

  function arc(from: number, to: number, r: number) {
    if (to - from < 0.01) return "";
    return `M${point(from, r)} A${r},${r} 0 ${to - from > 180 ? 1 : 0} 1 ${point(to, r)}`;
  }
</script>

<div class="wrap">
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <svg viewBox="0 0 100 100" class="knob" class:disabled={!enabled} role="slider" tabindex={enabled ? 0 : -1}
    aria-valuemin={minimum} aria-valuemax={maximum} aria-valuenow={shown}
    onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up}
    onwheel={(e) => { if (enabled) { e.preventDefault(); nudge(e.deltaY < 0 ? 1 : -1); } }}
    onkeydown={(e) => { if (e.key === "ArrowUp" || e.key === "ArrowRight") nudge(1); else if (e.key === "ArrowDown" || e.key === "ArrowLeft") nudge(-1); }}>
    <path d={arc(135, 405, 42)} class="track" />
    <path d={arc(135, angle, 42)} class="value" style:stroke={color} />
    <circle cx="50" cy="50" r="30" class="body" />
    <line x1="50" y1="50" x2={50 + 24 * Math.cos((angle * Math.PI) / 180)} y2={50 + 24 * Math.sin((angle * Math.PI) / 180)}
      class="mark" style:stroke={color} />
  </svg>
  {#if props.show_value !== false || draft !== null}
    <div class="val" class:draft={draft !== null}>{formatNumber(shown, props.decimals)}<span class="unit">{unit}</span></div>
  {/if}
</div>

<style>
  .wrap {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    min-height: 0;
    gap: 2px;
  }

  .knob {
    flex: 1;
    min-height: 0;
    width: 100%;
    cursor: ns-resize;
    touch-action: none;
    outline: none;
  }

  .knob.disabled {
    cursor: default;
    opacity: 0.6;
  }

  path {
    fill: none;
    stroke-width: 7;
    stroke-linecap: round;
  }

  .track {
    stroke: var(--border);
  }

  .body {
    fill: var(--bg-elev2);
    stroke: var(--border);
  }

  .mark {
    stroke-width: 4;
    stroke-linecap: round;
  }

  .val {
    font-weight: 650;
    font-size: 18px;
    font-variant-numeric: tabular-nums;
  }

  .val.draft {
    color: var(--warn);
  }

  .unit {
    font-size: 12px;
    color: var(--text-dim);
    margin-left: 4px;
    font-weight: 400;
  }
</style>
