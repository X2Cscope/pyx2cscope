<script lang="ts">
  // One variable with the control of its type: switch / LED, enum buttons, bit field, array bars, or a
  // number with slider and input; a sparkline of the recent values below.
  import { describe, enumName } from "../../lib/describe.svelte";
  import { app, formatValue, valueKey } from "../../lib/state.svelte";
  import type { Widget } from "../../lib/types";
  import { historyTick, lastValues } from "../history.svelte";
  import Sparkline from "../Sparkline.svelte";

  let { widget, kind, value, minimum, maximum, step, enabled, onwrite }: {
    widget: Widget; kind: string; value: any; minimum: number; maximum: number; step: number; enabled: boolean;
    onwrite: (v: number, options?: { element?: number }) => void;
  } = $props();

  const SPARK_POINTS = 240;
  let draft = $state<number | null>(null);
  const d = $derived(app.status?.connected ? describe(widget.name, widget.sfr) : null);
  const bits = $derived(Math.min(32, Math.max(1, d?.bit_size || (d?.byte_size ?? 2) * 8)));
  // what is shown is chosen in the settings (missing settings: value, slider and input yes, line no)
  const p = $derived(widget.props);
  const showValue = $derived(p.show_value !== false);
  const showTrend = $derived(kind === "trend" || p.show_trend === true);
  const showSlider = $derived(p.show_slider !== false);
  const showInput = $derived(p.show_input !== false);
  const history = $derived.by(() => {
    void historyTick.n;
    return !showTrend || kind === "array" || kind === "enum" || kind === "bool" ? [] : lastValues(valueKey(widget.name, widget.sfr), SPARK_POINTS);
  });

  function write(v: number) {
    draft = null;
    onwrite(v);
  }
</script>

<div class="body">
  {#if value === undefined || value === null}
    <div class="big dim">–</div>
  {:else if kind === "bool"}
    <div class="row boolrow">
      {#if widget.writable}
        <button class="switch-ctl" class:on={!!value} disabled={!enabled} onclick={() => write(value ? 0 : 1)}
          role="switch" aria-checked={!!value} aria-label={widget.label || widget.name}
          style:--on={p.color || "var(--ok)"}><span class="thumb"></span></button>
      {:else}
        <div class="led" class:on={!!value} style:--on={p.color || "var(--ok)"}></div>
      {/if}
      {#if p.show_state === true}<span class="state" class:dim={!value}>{value ? "ON" : "OFF"}</span>{/if}
    </div>
  {:else if kind === "enum" && d}
    <div class="enum">
      {#each Object.entries(d.enum) as [label, v] (label)}
        <button class:on={value === v} disabled={!enabled || !widget.writable} onclick={() => write(v)}>{label}</button>
      {/each}
    </div>
  {:else if kind === "bits"}
    {#if showValue}<div class="big mono">{formatValue(value)}<span class="unit">{widget.unit}</span></div>{/if}
    <div class="bits">
      {#each { length: bits } as _, i (i)}
        {@const bit = bits - 1 - i}
        <button class="bit mono" class:on={(Number(value) >> bit) & 1} disabled={!enabled || !widget.writable}
          onclick={() => write(Number(value) ^ (1 << bit))} title="bit {bit}">{bit}</button>
      {/each}
    </div>
  {:else if kind === "array" && Array.isArray(value)}
    {@const values = value as number[]}
    {@const top = Math.max(...values.map((v) => Math.abs(Number(v) || 0)), 1e-9)}
    <div class="bars">
      {#each values as v, i (i)}
        <div class="bar" title="[{i}] = {formatValue(v)}">
          <div class="fill" class:neg={v < 0} style:height="{(Math.abs(Number(v) || 0) / top) * 100}%"
            style:background={v < 0 ? null : widget.props.color || null}></div>
        </div>
      {/each}
    </div>
  {:else if kind === "label"}
    <div class="big mono">{formatValue(value)}<span class="unit">{widget.unit}</span></div>
  {:else}
    {#if showValue || !widget.writable}
      <div class="big mono">{enumName(d, value) ?? formatValue(draft ?? value, 5)}<span class="unit">{widget.unit}</span></div>
    {/if}
    {#if widget.writable && kind !== "trend" && (showSlider || showInput)}
      <div class="row slider">
        {#if showSlider}
          <input type="range" min={minimum} max={maximum} {step} value={draft ?? value} disabled={!enabled}
            style:accent-color={widget.props.color || null}
            oninput={(e) => (draft = Number(e.currentTarget.value))} onchange={(e) => write(Number(e.currentTarget.value))} />
        {/if}
        {#if showInput}
          <input type="number" class="num" class:grow={!showSlider} {step} placeholder="set" disabled={!enabled}
            onkeydown={(e) => { if (e.key === "Enter") { write(Number(e.currentTarget.value)); e.currentTarget.value = ""; } }} />
        {/if}
      </div>
    {/if}
  {/if}
</div>
{#if history.length > 1}
  <div class="trend"><Sparkline values={history} height={kind === "trend" ? 80 : 28} color={widget.props.color || undefined} /></div>
{/if}

<style>
  .body {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 8px;
  }

  .big {
    font-size: 28px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .unit {
    font-size: 14px;
    color: var(--text-dim);
    margin-left: 6px;
    font-weight: 400;
  }

  .boolrow {
    gap: 10px;
  }

  /* a plain switch: track and thumb, nothing else */
  .switch-ctl {
    position: relative;
    width: 52px;
    height: 28px;
    min-width: 52px;
    padding: 0;
    border: 0;
    border-radius: 14px;
    background: var(--border);
    transition: background 0.15s;
  }

  .switch-ctl .thumb {
    position: absolute;
    top: 3px;
    left: 3px;
    width: 22px;
    height: 22px;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
    transition: transform 0.15s;
  }

  .switch-ctl.on {
    background: var(--on);
  }

  .switch-ctl.on .thumb {
    transform: translateX(24px);
  }

  .switch-ctl:disabled {
    opacity: 0.55;
  }

  .state {
    font-weight: 600;
    font-size: 13px;
  }

  .led {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    background: var(--border);
  }

  .led.on {
    background: var(--on);
    box-shadow: 0 0 12px var(--on);
  }

  .enum {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .enum button {
    height: 40px;
    min-width: 64px;
  }

  .enum button.on {
    border-color: var(--accent);
    background: var(--accent-soft);
    font-weight: 600;
  }

  .bits {
    display: flex;
    flex-wrap: wrap;
    gap: 3px;
  }

  .bit {
    width: 30px;
    height: 30px;
    padding: 0;
    font-size: 11px;
  }

  .bit.on {
    background: color-mix(in srgb, var(--ok) 30%, transparent);
    border-color: var(--ok);
  }

  .bars {
    flex: 1;
    display: flex;
    align-items: flex-end;
    gap: 2px;
    min-height: 40px;
  }

  .bar {
    flex: 1;
    height: 100%;
    display: flex;
    align-items: flex-end;
  }

  .fill {
    width: 100%;
    background: var(--info);
    border-radius: 2px 2px 0 0;
  }

  .fill.neg {
    background: var(--warn);
  }

  .slider input[type="range"] {
    flex: 1;
    accent-color: var(--accent);
    height: 28px;
  }

  .num {
    width: 90px;
  }

  .trend {
    margin-top: 4px;
  }
</style>
