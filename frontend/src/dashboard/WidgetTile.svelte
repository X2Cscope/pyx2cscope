<script lang="ts">
  // One dashboard widget: frame, title and the body of its type (see registry.ts). Writes go through
  // the backend, which checks Read/write, the limits and ramps the value.
  import Icon from "../components/Icon.svelte";
  import { api, errorText } from "../lib/api";
  import { describe } from "../lib/describe.svelte";
  import { app, formatValue, toast, valueKey } from "../lib/state.svelte";
  import type { Widget } from "../lib/types";
  import { VALUE_KINDS, widgetType } from "./registry";
  import Bar from "./widgets/Bar.svelte";
  import Gauge from "./widgets/Gauge.svelte";
  import Knob from "./widgets/Knob.svelte";
  import Led from "./widgets/Led.svelte";
  import Logger from "./widgets/Logger.svelte";
  import MultiTrend from "./widgets/MultiTrend.svelte";
  import Numeric from "./widgets/Numeric.svelte";
  import Picture from "./widgets/Picture.svelte";
  import PushButton from "./widgets/PushButton.svelte";
  import ScopeControl from "./widgets/ScopeControl.svelte";
  import ScopePlot from "./widgets/ScopePlot.svelte";
  import RestoreButton from "./widgets/RestoreButton.svelte";
  import ScriptButton from "./widgets/ScriptButton.svelte";
  import ValueWidget from "./widgets/ValueWidget.svelte";
  import XYPlot from "./widgets/XYPlot.svelte";

  let { widget, editing, selected = false, onsettings, onremove }: {
    widget: Widget; editing: boolean; selected?: boolean; onsettings: () => void; onremove: () => void;
  } = $props();

  const LARGE_RANGE = 1e12;
  const DEFAULT_SPAN = 1000;
  let busy = $state(false);

  const type = $derived(widgetType(widget.kind));
  const bound = $derived(type.binding === "one" && !!widget.name);
  const d = $derived(bound && app.status?.connected ? describe(widget.name, widget.sfr) : null);
  const kind = $derived(widget.kind === "auto" ? (d?.kind ?? "int") : widget.kind);
  const key = $derived(valueKey(widget.name, widget.sfr));
  // gain and offset: shown = raw · gain + offset for numbers (not for switches, enums and bit fields);
  // limits, step and written values are in these units, the backend writes the raw value
  const gain = $derived(Number(widget.props.gain) || 1);
  const offset = $derived(Number(widget.props.offset) || 0);
  const scaled = $derived((gain !== 1 || offset !== 0) && !["bool", "enum", "bits", "led"].includes(kind));
  const scale = (v: unknown): any => (typeof v === "number" ? v * gain + offset
    : Array.isArray(v) ? v.map(scale) : v);
  const raw = $derived(bound ? app.dashboardValues[key] : undefined);
  const value = $derived(scaled ? scale(raw) : raw);
  const ramping = $derived(bound && (app.dashboard?.ramping.includes(key) ?? false));
  const armed = $derived(!!app.dashboard?.armed);
  const canWrite = $derived(widget.writable && armed && !editing && !!app.status?.connected && !busy);
  // the type's range in the widget's units (a negative gain swaps the ends)
  const typeRange = $derived.by(() => {
    const lo = d?.minimum, hi = d?.maximum;
    if (!scaled || lo == null || hi == null) return [lo, hi];
    const a = lo * gain + offset, b = hi * gain + offset;
    return [Math.min(a, b), Math.max(a, b)];
  });
  const minimum = $derived(finite(widget.minimum ?? typeRange[0], 0, -DEFAULT_SPAN));
  const maximum = $derived(finite(widget.maximum ?? typeRange[1], 100, DEFAULT_SPAN));
  const step = $derived(widget.step ?? (d?.integer === false ? (maximum - minimum) / 1000 : 1));
  const title = $derived(widget.label || widget.name || (widget.kind === "group" || widget.kind === "text" ? "" : type.title));
  // no background or frame unless "Background and frame" is set (the group always has its frame)
  const card = $derived(widget.props.card === true && widget.kind !== "group");
  const showTitle = $derived(!["text", "picture", "group", "button", "restore"].includes(widget.kind) && !!title && widget.props.show_title !== false);

  /** A limit of the variable type, replaced when missing or too large for a slider. */
  function finite(v: number | null | undefined, missing: number, huge: number): number {
    if (v === null || v === undefined || !Number.isFinite(v)) return missing;
    return Math.abs(v) < LARGE_RANGE ? v : huge;
  }

  async function write(target: number, options: { element?: number; confirmed?: boolean } = {}) {
    if (!canWrite && !options.confirmed) return;
    if (!widget.writable || !armed || !app.status?.connected) return;
    if (widget.props.confirm && !options.confirmed && !confirm(`Write ${formatValue(target)} to ${widget.name}?`)) return;
    busy = true;
    try {
      await api.post("/api/dashboard/write", { id: widget.id, value: target, element: options.element ?? null });
    } catch (e) {
      toast(`${title || widget.name}: ${errorText(e)}`, "error");
    } finally {
      busy = false;
    }
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="tile kind-{widget.kind}" class:editing class:selected class:armed={armed && widget.writable && card}
  class:card style:background={widget.props.background || null} style:color={widget.props.text_color || null}
  style:border-color={widget.kind === "group" ? widget.props.color || null : null}
  ondblclick={(e) => { if (editing) { e.stopPropagation(); onsettings(); } }}>
  {#if widget.kind === "group"}
    <div class="grouptitle" style:color={widget.props.text_color || null}>{widget.label}</div>
  {/if}
  {#if showTitle || ramping}
    <div class="head row">
      <span class="title grow" title={widget.name || type.title}>{showTitle ? title : ""}</span>
      {#if ramping}<span class="badge warn small">ramping</span>{/if}
    </div>
  {/if}
  {#if editing}
    <div class="tools">
      <button class="ghost small icon" onclick={onsettings} title="Settings (double-click)"><Icon name="edit" size={13} /></button>
      <button class="ghost small icon danger" onclick={onremove} title="Remove (Del)"><Icon name="trash" size={13} /></button>
    </div>
  {/if}

  <div class="content">
    {#if widget.kind === "gauge"}
      <Gauge {value} {minimum} {maximum} unit={widget.unit} props={widget.props} />
    {:else if widget.kind === "numeric"}
      <Numeric {value} unit={widget.unit} props={widget.props} />
    {:else if widget.kind === "bar"}
      <Bar {value} {minimum} {maximum} unit={widget.unit} props={widget.props} />
    {:else if widget.kind === "led"}
      <Led {value} props={widget.props} />
    {:else if widget.kind === "knob"}
      <Knob {value} {minimum} {maximum} {step} unit={widget.unit} props={widget.props} enabled={canWrite} onwrite={(v) => write(v)} />
    {:else if widget.kind === "button"}
      <PushButton {value} title={title || "Button"} props={widget.props} enabled={canWrite} onwrite={write} />
    {:else if widget.kind === "multitrend"}
      <MultiTrend vars={widget.vars} props={widget.props} />
    {:else if widget.kind === "xy"}
      <XYPlot vars={widget.vars} props={widget.props} />
    {:else if widget.kind === "restore"}
      <RestoreButton title={widget.label || "Restore"} props={widget.props} enabled={armed && !editing && !!app.status?.connected} />
    {:else if widget.kind === "script"}
      <ScriptButton {widget} enabled={armed && !editing} />
    {:else if widget.kind === "logger"}
      <Logger {widget} enabled={!editing} />
    {:else if widget.kind === "scope"}
      <ScopePlot props={widget.props} />
    {:else if widget.kind === "scopectl"}
      <ScopeControl props={widget.props} enabled={!editing} />
    {:else if widget.kind === "picture"}
      <Picture props={widget.props} {editing} />
    {:else if widget.kind === "text"}
      <div class="text" style:font-size="{widget.props.size ?? 18}px" style:text-align={widget.props.align ?? "left"}
        style:font-weight={widget.props.bold ? 650 : 400}>{widget.props.text ?? ""}</div>
    {:else if widget.kind === "group"}
      <span></span>
    {:else if VALUE_KINDS.includes(widget.kind)}
      <ValueWidget {widget} {kind} {value} {minimum} {maximum} {step} enabled={canWrite} onwrite={write} />
    {/if}
  </div>
</div>

<style>
  .tile {
    position: relative;
    height: 100%;
    display: flex;
    flex-direction: column;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 4px 6px;
    overflow: hidden;
    transition: border-color 0.15s;
  }

  .tile.card {
    background: var(--bg-elev);
    border-color: var(--border);
    padding: 10px 12px;
  }

  .tile.kind-group {
    border: 2px solid var(--border);
    background: transparent;
    padding-top: 18px;
    overflow: visible;
  }

  .grouptitle {
    position: absolute;
    top: -10px;
    left: 12px;
    padding: 0 6px;
    background: var(--bg);
    font-weight: 600;
    font-size: 13px;
    color: var(--text-dim);
  }

  .tile.armed {
    border-color: color-mix(in srgb, var(--warn) 40%, var(--border));
  }

  /* edit mode: nothing around a widget; a faint outline on hover, the accent contour when selected */
  .tile.editing {
    cursor: move;
    overflow: visible;
  }

  .tile.editing:hover:not(.selected) {
    outline: 1px dashed color-mix(in srgb, var(--text-dim) 55%, transparent);
    outline-offset: 1px;
  }

  .tile.selected {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }

  .tools {
    position: absolute;
    top: -12px;
    right: -6px;
    z-index: 3;
    display: none;
    gap: 2px;
    padding: 1px 3px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg-elev);
  }

  .tile.selected .tools,
  .tile.editing:hover .tools {
    display: flex;
  }

  .head {
    gap: 6px;
    min-height: 22px;
    flex: none;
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

  .content {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  .text {
    white-space: pre-wrap;
    line-height: 1.25;
    overflow: hidden;
  }
</style>
