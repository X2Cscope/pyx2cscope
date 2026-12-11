<script lang="ts">
  // One variable against another with a fading trail (e.g. alpha/beta currents give a circle).
  import { onDestroy, onMount } from "svelte";
  import { valueKey } from "../../lib/state.svelte";
  import type { WidgetVar } from "../../lib/types";
  import { historyTick, pairs } from "../history.svelte";
  import { formatNumber, niceTicks, propNumber } from "../registry";

  let { vars, props }: { vars: WidgetVar[]; props: Record<string, any> } = $props();

  const PAD_LEFT = 44;
  const PAD_BOTTOM = 22;
  const PAD = 8;
  const TICKS = 4;
  let canvas: HTMLCanvasElement | undefined = $state();
  let box: HTMLDivElement | undefined = $state();
  let observer: ResizeObserver | null = null;
  let size = $state({ w: 200, h: 200 });

  onMount(() => {
    observer = new ResizeObserver(() => {
      if (box) size = { w: box.clientWidth, h: box.clientHeight };
    });
    if (box) observer.observe(box);
  });
  onDestroy(() => observer?.disconnect());

  function css(name: string) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function range(values: number[], lo: number | null, hi: number | null): [number, number] {
    if (lo !== null && hi !== null && hi > lo) return [lo, hi];
    let min = Infinity;
    let max = -Infinity;
    for (const v of values) {
      if (v < min) min = v;
      if (v > max) max = v;
    }
    if (!Number.isFinite(min)) return [-1, 1];
    if (min === max) return [min - 1, max + 1];
    const pad = (max - min) * 0.08;
    return [lo ?? min - pad, hi ?? max + pad];
  }

  $effect(() => {
    void historyTick.n;
    if (!canvas || vars.length < 2) return;
    const { w, h } = size;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, w * dpr);
    canvas.height = Math.max(1, h * dpr);
    const ctx = canvas.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const trail = Math.max(2, propNumber(props, "trail") ?? 300);
    const { x, y } = pairs(valueKey(vars[0].name, vars[0].sfr), valueKey(vars[1].name, vars[1].sfr), trail);
    let [x0, x1] = range(x, propNumber(props, "x_min"), propNumber(props, "x_max"));
    let [y0, y1] = range(y, propNumber(props, "y_min"), propNumber(props, "y_max"));
    const pw = w - PAD_LEFT - PAD;
    const ph = h - PAD - PAD_BOTTOM;
    if (pw <= 10 || ph <= 10) return;
    if (props.equal) {
      // same units per pixel on both axes (a circle stays round)
      const scale = Math.max((x1 - x0) / pw, (y1 - y0) / ph);
      const cx = (x0 + x1) / 2;
      const cy = (y0 + y1) / 2;
      [x0, x1] = [cx - (scale * pw) / 2, cx + (scale * pw) / 2];
      [y0, y1] = [cy - (scale * ph) / 2, cy + (scale * ph) / 2];
    }
    const px = (v: number) => PAD_LEFT + ((v - x0) / (x1 - x0)) * pw;
    const py = (v: number) => PAD + ph - ((v - y0) / (y1 - y0)) * ph;

    ctx.font = "10px system-ui";
    ctx.strokeStyle = css("--grid");
    ctx.fillStyle = css("--axis");
    ctx.lineWidth = 1;
    for (const t of niceTicks(x0, x1, TICKS)) {
      ctx.beginPath();
      ctx.moveTo(px(t), PAD);
      ctx.lineTo(px(t), PAD + ph);
      ctx.stroke();
      ctx.textAlign = "center";
      ctx.fillText(formatNumber(t, null), px(t), h - 6);
    }
    for (const t of niceTicks(y0, y1, TICKS)) {
      ctx.beginPath();
      ctx.moveTo(PAD_LEFT, py(t));
      ctx.lineTo(PAD_LEFT + pw, py(t));
      ctx.stroke();
      ctx.textAlign = "right";
      ctx.fillText(formatNumber(t, null), PAD_LEFT - 4, py(t) + 3);
    }

    const color = props.color || vars[1].color || css("--accent");
    const n = x.length;
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 1.5;
    for (let i = 1; i < n; i++) {
      ctx.globalAlpha = 0.12 + 0.88 * (i / n);          // older points fade out
      if (props.mode === "scatter") {
        ctx.fillRect(px(x[i]) - 1.5, py(y[i]) - 1.5, 3, 3);
      } else {
        ctx.beginPath();
        ctx.moveTo(px(x[i - 1]), py(y[i - 1]));
        ctx.lineTo(px(x[i]), py(y[i]));
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;
    if (n) {
      ctx.beginPath();
      ctx.arc(px(x[n - 1]), py(y[n - 1]), 4.5, 0, Math.PI * 2);
      ctx.fill();
    }
  });
</script>

<div class="xy" bind:this={box}>
  {#if vars.length < 2}
    <div class="dim empty">Choose two variables (X, then Y) in the settings.</div>
  {:else}
    <canvas bind:this={canvas} style:width="{size.w}px" style:height="{size.h}px"></canvas>
    <span class="axis x dim">{vars[0].label || vars[0].name}</span>
    <span class="axis y dim">{vars[1].label || vars[1].name}</span>
  {/if}
</div>

<style>
  .xy {
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 0;
    overflow: hidden;
  }

  canvas {
    position: absolute;
    inset: 0;
  }

  .axis {
    position: absolute;
    font-size: 10.5px;
    background: var(--bg-elev);
    padding: 0 3px;
    border-radius: 3px;
  }

  .axis.x {
    right: 8px;
    bottom: 22px;
  }

  .axis.y {
    left: 46px;
    top: 4px;
  }

  .empty {
    height: 100%;
    display: grid;
    place-items: center;
    font-size: 12px;
    text-align: center;
  }
</style>
