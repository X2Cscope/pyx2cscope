<script lang="ts">
  // The value of a watch row, editable in place: switch (bool), list (enum), click-to-edit number otherwise.
  // Numbers are edited in the shown units: raw = (value - offset) / scaling. After writing, the value the
  // target holds is read back; if the firmware changed it right away, this is shown.
  import { api, errorText } from "../lib/api";
  import { enumName } from "../lib/describe.svelte";
  import { formatDecimals, formatValue, toast } from "../lib/state.svelte";
  import type { VariableDescription } from "../lib/types";

  let { name, sfr, raw, description, scaling = 1, offset = 0, unit = "", error = null, editable = true }: {
    name: string; sfr: boolean; raw: any; description: VariableDescription | null; scaling?: number; offset?: number;
    unit?: string; error?: string | null; editable?: boolean;
  } = $props();

  let editing = $state(false);
  let text = $state("");
  let busy = $state(false);
  let note = $state("");
  let noteTimer: ReturnType<typeof setTimeout> | undefined;
  let input: HTMLInputElement | undefined = $state();

  const kind = $derived(description?.kind ?? "int");
  const shown = $derived(typeof raw === "number" ? raw * scaling + offset : raw);
  const range = $derived(description && description.minimum !== null && description.maximum !== null
    ? `${description.minimum * scaling + offset} … ${description.maximum * scaling + offset}` : "");

  function showNote(message: string) {
    note = message;
    clearTimeout(noteTimer);
    noteTimer = setTimeout(() => (note = ""), 4000);
  }

  async function writeRaw(value: number) {
    busy = true;
    try {
      const result = await api.post<{ value: number }>("/api/write", { name, sfr, value });
      const back = result.value;
      if (typeof back === "number" && back !== value) {
        showNote(`wrote ${formatValue(value * scaling + offset)}, target has ${formatValue(back * scaling + offset)}: the firmware changes this variable`);
      } else {
        showNote("written");
      }
    } catch (e) {
      toast(`${name}: ${errorText(e)}`, "error");
    } finally {
      busy = false;
    }
  }

  function parse(textValue: string): number {
    const t = textValue.trim();
    if (/^0x[0-9a-f]+$/i.test(t)) return parseInt(t, 16);
    if (/^0b[01]+$/i.test(t)) return parseInt(t.slice(2), 2);
    return Number(t);
  }

  async function commit() {
    if (!editing) return;
    editing = false;
    if (!text.trim()) return;
    let value = parse(text);
    if (Number.isNaN(value)) return toast(`${text} is not a number`, "error");
    if (/^0[xb]/i.test(text.trim())) {
      // hex and binary are raw values
    } else {
      value = (value - offset) / (scaling || 1);
    }
    if (description?.integer !== false) value = Math.round(value);
    await writeRaw(value);
  }

  function start() {
    if (!editable || busy || kind === "array") return;
    text = typeof shown === "number" ? String(+shown.toPrecision(10)) : "";
    editing = true;
    requestAnimationFrame(() => {
      input?.focus();
      input?.select();
    });
  }
</script>

<div class="cell">
  {#if error}
    <span class="err" title={error}>{error}</span>
  {:else if kind === "bool" && editable}
    <label class="switch" title="Write 0 / 1">
      <input type="checkbox" checked={!!raw} disabled={busy} onchange={(e) => writeRaw(e.currentTarget.checked ? 1 : 0)} />
      <span></span>
    </label>
    <span class="mono">{formatValue(raw)}</span>
  {:else if kind === "enum" && description && editable}
    <select value={raw} disabled={busy} onchange={(e) => writeRaw(Number(e.currentTarget.value))}>
      {#each Object.entries(description.enum) as [label, v] (label)}<option value={v}>{label} ({v})</option>{/each}
      {#if raw !== null && raw !== undefined && !enumName(description, raw)}<option value={raw}>{raw}</option>{/if}
    </select>
  {:else if editing}
    <input bind:this={input} class="edit mono" bind:value={text} onblur={commit} placeholder={range}
      title="Enter writes, Esc cancels. Hex 0x.. and binary 0b.. are raw values."
      onkeydown={(e) => { if (e.key === "Enter") commit(); else if (e.key === "Escape") editing = false; }} />
  {:else}
    <button class="value mono" class:editable={editable && kind !== "array"} onclick={start} disabled={busy}
      title={`${formatValue(shown, 10)}${editable && kind !== "array" ? ` · click to write${range ? ` (range ${range})` : ""}` : ""}`}>
      <!-- at most 4 decimals; the tooltip and the edit field show the whole number -->
      {formatDecimals(shown)}{#if unit}<span class="unit">{unit}</span>{/if}
    </button>
  {/if}
  {#if note}<span class="note" class:ok={note === "written"}>{note}</span>{/if}
</div>

<style>
  .cell {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 120px;
  }

  .value {
    height: 26px;
    padding: 0 8px;
    border: 1px solid transparent;
    background: transparent;
    font-size: 14px;
    font-weight: 600;
    justify-content: flex-start;
  }

  .value.editable {
    cursor: text;
  }

  .value.editable:hover {
    border-color: var(--border);
    background: var(--bg);
  }

  .edit {
    width: 140px;
    height: 26px;
  }

  .unit {
    margin-left: 5px;
    font-weight: 400;
    color: var(--text-dim);
    font-size: 12px;
  }

  .note {
    font-size: 11.5px;
    color: var(--warn);
    white-space: nowrap;
  }

  .note.ok {
    color: var(--ok);
  }

  .err {
    color: var(--err);
  }

  select {
    height: 26px;
  }
</style>
