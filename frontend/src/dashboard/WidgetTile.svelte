<script lang="ts">
  // One dashboard tile. The control is chosen from the variable type (or the kind set by the user).
  import Icon from "../components/Icon.svelte";
  import { api, errorText } from "../lib/api";
  import { describe, enumName } from "../lib/describe.svelte";
  import { app, formatValue, toast, valueKey } from "../lib/state.svelte";
  import type { Widget } from "../lib/types";
  import Sparkline from "./Sparkline.svelte";

  let { widget, editing, history, onsettings, onremove }: {
    widget: Widget; editing: boolean; history: number[]; onsettings: () => void; onremove: () => void;
  } = $props();

  let draft = $state<number | null>(null);
  let busy = $state(false);

  const d = $derived(describe(widget.name, widget.sfr));
  const kind = $derived(widget.kind === "auto" ? (d?.kind ?? "int") : widget.kind);
  const value = $derived(app.dashboardValues[valueKey(widget.name, widget.sfr)]);
  const ramping = $derived(app.dashboard?.ramping.includes(valueKey(widget.name, widget.sfr)) ?? false);
  const changed = $derived(app.dashboard?.changed.some((k) => k === valueKey(widget.name, widget.sfr) || k.startsWith(`${valueKey(widget.name, widget.sfr)}[`)) ?? false);
  const armed = $derived(!!app.dashboard?.armed);
  const canWrite = $derived(widget.writable && armed && !editing && !!app.status?.connected);
  const minimum = $derived(widget.minimum ?? d?.minimum ?? 0);
  const maximum = $derived(widget.maximum ?? d?.maximum ?? 100);
  const sliderMin = $derived(Number.isFinite(minimum) && Math.abs(minimum) < 1e12 ? minimum : -1000);
  const sliderMax = $derived(Number.isFinite(maximum) && Math.abs(maximum) < 1e12 ? maximum : 1000);
  const step = $derived(widget.step ?? (d?.integer === false ? (sliderMax - sliderMin) / 1000 : 1));
  const title = $derived(widget.label || widget.name);

  async function write(target: number, element: number | null = null) {
    if (!canWrite) return;
    busy = true;
    try {
      await api.post("/api/dashboard/write", { id: widget.id, value: target, element });
    } catch (e) {
      toast(`${title}: ${errorText(e)}`, "error");
    } finally {
      busy = false;
      draft = null;
    }
  }

  function gaugePath(fraction: number) {
    const f = Math.max(0, Math.min(1, fraction));
    const angle = Math.PI * (1 - f);
    const x = 50 + 40 * Math.cos(angle);
    const y = 50 - 40 * Math.sin(angle);
    return `M10,50 A40,40 0 0 1 ${x.toFixed(2)},${y.toFixed(2)}`;
  }

  const fraction = $derived(typeof value === "number" ? (value - sliderMin) / (sliderMax - sliderMin || 1) : 0);
  const bits = $derived(Math.min(32, Math.max(1, (d?.bit_size || (d?.byte_size ?? 2) * 8))));
</script>

<div class="tile" class:editing class:changed class:armed>
  <div class="head row">
    <span class="title grow" title={widget.name}>{title}</span>
    {#if ramping}<span class="badge warn small">ramping</span>{/if}
    {#if changed && !editing}<span class="badge small" title="Changed since arming; Restore writes the old value back">changed</span>{/if}
    {#if editing}
      <button class="ghost small icon" onclick={onsettings} title="Settings"><Icon name="edit" size={13} /></button>
      <button class="ghost small icon danger" onclick={onremove} title="Remove"><Icon name="trash" size={13} /></button>
    {/if}
  </div>

  <div class="body">
    {#if value === undefined || value === null}
      <div class="big dim">–</div>
    {:else if kind === "bool"}
      {#if widget.writable}
        <button class="toggle" class:on={!!value} disabled={!canWrite || busy} onclick={() => write(value ? 0 : 1)}>
          <span class="knob"></span>{value ? "ON" : "OFF"}
        </button>
      {:else}
        <div class="led" class:on={!!value}></div>
      {/if}
    {:else if kind === "enum" && d}
      <div class="enum">
        {#each Object.entries(d.enum) as [label, v] (label)}
          <button class:on={value === v} disabled={!canWrite || busy || !widget.writable} onclick={() => write(v)}>{label}</button>
        {/each}
      </div>
    {:else if kind === "bits"}
      <div class="big mono">{formatValue(value)}<span class="unit">{widget.unit}</span></div>
      <div class="bits">
        {#each { length: bits } as _, i (i)}
          {@const bit = bits - 1 - i}
          <button class="bit mono" class:on={(Number(value) >> bit) & 1} disabled={!canWrite || busy || !widget.writable}
            onclick={() => write(Number(value) ^ (1 << bit))} title="bit {bit}">{bit}</button>
        {/each}
      </div>
    {:else if kind === "array" && Array.isArray(value)}
      {@const values = value as number[]}
      {@const top = Math.max(...values.map((v) => Math.abs(Number(v) || 0)), 1e-9)}
      <div class="bars">
        {#each values as v, i (i)}
          <div class="bar" title="[{i}] = {formatValue(v)}">
            <div class="fill" class:neg={v < 0} style:height="{(Math.abs(Number(v) || 0) / top) * 100}%"></div>
          </div>
        {/each}
      </div>
    {:else if kind === "gauge"}
      <svg viewBox="0 0 100 60" class="gauge">
        <path d={gaugePath(1)} class="track" />
        <path d={gaugePath(fraction)} class="value" />
        <text x="50" y="50" text-anchor="middle">{formatValue(value, 4)}</text>
      </svg>
      <div class="row dim range"><span>{sliderMin}</span><span class="grow"></span><span>{widget.unit}</span><span class="grow"></span><span>{sliderMax}</span></div>
    {:else if kind === "label"}
      <div class="big mono">{formatValue(value)}<span class="unit">{widget.unit}</span></div>
    {:else}
      <div class="big mono">{enumName(d, value) ?? formatValue(draft ?? value, 5)}<span class="unit">{widget.unit}</span></div>
      {#if widget.writable && kind !== "trend"}
        <div class="row slider">
          <input type="range" min={sliderMin} max={sliderMax} {step} value={draft ?? value} disabled={!canWrite || busy}
            oninput={(e) => (draft = Number(e.currentTarget.value))} onchange={(e) => write(Number(e.currentTarget.value))} />
          <input type="number" class="num" {step} placeholder="set" disabled={!canWrite || busy}
            onkeydown={(e) => { if (e.key === "Enter") { write(Number(e.currentTarget.value)); e.currentTarget.value = ""; } }} />
        </div>
      {/if}
    {/if}
  </div>

  {#if kind !== "array" && kind !== "enum" && history.length > 1}
    <div class="trend"><Sparkline values={history} height={kind === "trend" ? 80 : 28} /></div>
  {/if}
</div>

<style>
  .tile {
    height: 100%;
    display: flex;
    flex-direction: column;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
    overflow: hidden;
    transition: border-color 0.15s;
  }

  .tile.armed {
    border-color: color-mix(in srgb, var(--warn) 40%, var(--border));
  }

  .tile.changed {
    box-shadow: inset 3px 0 0 var(--warn);
  }

  .tile.editing {
    border-style: dashed;
    cursor: move;
  }

  .head {
    gap: 6px;
    min-height: 22px;
  }

  .title {
    font-size: 12.5px;
    color: var(--text-dim);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .small {
    height: 18px;
    font-size: 10.5px;
  }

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

  .toggle {
    height: 52px;
    width: 120px;
    border-radius: 26px;
    font-weight: 600;
    justify-content: flex-start;
    gap: 12px;
    padding: 0 8px;
  }

  .toggle .knob {
    width: 36px;
    height: 36px;
    border-radius: 50%;
    background: var(--border);
    transition: background 0.15s;
  }

  .toggle.on {
    border-color: var(--ok);
    background: color-mix(in srgb, var(--ok) 18%, transparent);
  }

  .toggle.on .knob {
    background: var(--ok);
  }

  .led {
    width: 44px;
    height: 44px;
    border-radius: 50%;
    background: var(--border);
  }

  .led.on {
    background: var(--ok);
    box-shadow: 0 0 18px var(--ok);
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

  .gauge {
    width: 100%;
    max-height: 120px;
  }

  .gauge path {
    fill: none;
    stroke-width: 8;
    stroke-linecap: round;
  }

  .gauge .track {
    stroke: var(--border);
  }

  .gauge .value {
    stroke: var(--accent);
  }

  .gauge text {
    fill: var(--text);
    font-size: 13px;
    font-weight: 600;
  }

  .range {
    font-size: 11px;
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
