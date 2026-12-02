<script lang="ts">
  import Icon from "../components/Icon.svelte";
  import ValueEditor from "../components/ValueEditor.svelte";
  import { api, errorText } from "../lib/api";
  import { describe, enumName } from "../lib/describe.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { app, formatValue, toast, valueKey } from "../lib/state.svelte";
  import type { WatchItem } from "../lib/types";

  const PERIODS = [0.05, 0.1, 0.25, 0.5, 1, 2, 5];
  let expanded = $state<Record<string, boolean>>({});

  async function add() {
    const picked = await pickVariables({ title: "Add to watch", multiple: true });
    for (const p of picked) {
      try {
        await api.post("/api/watch/items", { name: p.name, sfr: p.sfr });
      } catch (e) {
        toast(errorText(e), "error");
      }
    }
  }

  async function update(item: WatchItem, changes: Partial<WatchItem>) {
    try {
      await api.patch("/api/watch/items", { name: item.name, sfr: item.sfr, ...changes });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function remove(item: WatchItem) {
    await api.del("/api/watch/items", { name: item.name, sfr: item.sfr }).catch((e) => toast(errorText(e), "error"));
  }

  async function clearAll() {
    await api.put("/api/watch", { items: [], period_s: app.watchList.period_s });
  }

  async function readNow() {
    try {
      await api.post("/api/watch/read");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function setPeriod(value: number) {
    await api.put("/api/watch", { ...app.watchList, period_s: value });
  }

  async function move(index: number, delta: number) {
    const items = [...app.watchList.items];
    const target = index + delta;
    if (target < 0 || target >= items.length) return;
    [items[index], items[target]] = [items[target], items[index]];
    await api.put("/api/watch", { ...app.watchList, items });
  }

  function display(item: WatchItem) {
    const row = app.watchValues[valueKey(item.name, item.sfr)];
    if (!row) return { value: "–", raw: "–", error: null as string | null };
    const d = describe(item.name, item.sfr);
    const label = enumName(d, row.raw);
    return {
      value: label ? `${label}` : formatValue(row.value),
      raw: typeof row.raw === "number" && d?.integer && !Array.isArray(row.raw)
        ? `${row.raw} (0x${(row.raw >>> 0).toString(16).toUpperCase()})` : formatValue(row.raw),
      error: row.error,
    };
  }
</script>

<div class="page">
  <div class="toolbar row">
    <h2>Watch</h2>
    <span class="dim">{app.watchList.items.length} variables</span>
    <span class="grow"></span>
    <label class="row dim small">Update every
      <select value={app.watchList.period_s} onchange={(e) => setPeriod(Number(e.currentTarget.value))}>
        {#each PERIODS as p (p)}<option value={p}>{p < 1 ? `${p * 1000} ms` : `${p} s`}</option>{/each}
      </select>
    </label>
    <button onclick={readNow} disabled={!app.status?.connected} title="Read every variable now, also the ones not live"><Icon name="refresh" /> Read all</button>
    <button class="primary" onclick={add}><Icon name="plus" /> Add <kbd>Ctrl</kbd><kbd>K</kbd></button>
  </div>

  {#if app.watchList.items.length}
    <div class="card table">
      <table class="grid">
        <thead>
          <tr><th style="width:44px">Live</th><th>Name</th><th>Value</th><th>Raw</th><th>Unit</th><th style="width:90px">Scaling</th>
            <th style="width:90px">Offset</th><th>Write (raw)</th><th style="width:96px"></th></tr>
        </thead>
        <tbody>
          {#each app.watchList.items as item, i (valueKey(item.name, item.sfr))}
            {@const d = describe(item.name, item.sfr)}
            {@const shown = display(item)}
            {@const key = valueKey(item.name, item.sfr)}
            <tr>
              <td><label class="switch"><input type="checkbox" checked={item.live} onchange={(e) => update(item, { live: e.currentTarget.checked })} /><span></span></label></td>
              <td class="mono name">
                {#if d?.kind === "array"}
                  <button class="ghost small icon" onclick={() => (expanded[key] = !expanded[key])} title="Elements">
                    <span class="chev" class:open={expanded[key]}><Icon name="chevron" size={13} /></span></button>
                {/if}
                {item.name}
                {#if item.sfr}<span class="badge tag">SFR</span>{/if}
                {#if d}<span class="dim type">{d.type}{d.bit_size ? ` : ${d.bit_size}` : ""}{d.array_size ? `[${d.array_size}]` : ""}</span>{/if}
              </td>
              <td class="mono value" class:err={!!shown.error} title={shown.error ?? ""}>{shown.error ? shown.error : shown.value}</td>
              <td class="mono dim nowrap">{d?.kind === "array" ? "" : shown.raw}</td>
              <td><input class="cell" value={item.unit} onchange={(e) => update(item, { unit: e.currentTarget.value })} placeholder="–" /></td>
              <td><input class="cell" type="number" step="any" value={item.scaling} onchange={(e) => update(item, { scaling: Number(e.currentTarget.value) })} /></td>
              <td><input class="cell" type="number" step="any" value={item.offset} onchange={(e) => update(item, { offset: Number(e.currentTarget.value) })} /></td>
              <td>
                {#if app.status?.connected}
                  <ValueEditor name={item.name} sfr={item.sfr} current={app.watchValues[key]?.raw} description={d} onwritten={readNow} />
                {/if}
              </td>
              <td class="actions">
                <button class="ghost small icon" onclick={() => move(i, -1)} title="Up"><Icon name="up" size={13} /></button>
                <button class="ghost small icon" onclick={() => move(i, 1)} title="Down"><Icon name="down" size={13} /></button>
                <button class="ghost small icon danger" onclick={() => remove(item)} title="Remove"><Icon name="trash" size={13} /></button>
              </td>
            </tr>
            {#if d?.kind === "array" && expanded[key]}
              {@const values = app.watchValues[key]?.raw}
              <tr class="elements"><td></td><td colspan="8">
                <div class="elements-grid">
                  {#each Array.isArray(values) ? values : [] as v, index (index)}
                    <div class="element">
                      <span class="dim mono">[{index}]</span>
                      <span class="mono">{formatValue(v)}</span>
                      <ValueEditor name={`${item.name}[${index}]`} sfr={item.sfr} current={v} description={{ ...d, kind: d.integer ? "int" : "float", array_size: 0 }} onwritten={readNow} />
                    </div>
                  {/each}
                </div>
              </td></tr>
            {/if}
          {/each}
        </tbody>
      </table>
    </div>
  {:else}
    <div class="card empty">
      <Icon name="eye" size={32} />
      <div>The watch list is empty.</div>
      <div>Press <kbd>Ctrl</kbd> <kbd>K</kbd> or <b>Add</b> to search the variables of the firmware.</div>
      <button class="primary" onclick={add}><Icon name="plus" /> Add variables</button>
    </div>
  {/if}
</div>

<style>
  .page {
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .toolbar {
    gap: 10px;
  }

  .small {
    font-size: 12.5px;
  }

  .table {
    padding: 0;
    overflow: auto;
  }

  .name {
    white-space: nowrap;
  }

  .type {
    margin-left: 8px;
    font-size: 11.5px;
  }

  .tag {
    height: 18px;
    font-size: 10.5px;
    margin-left: 6px;
  }

  .value {
    font-size: 14px;
    font-weight: 600;
    min-width: 110px;
  }

  .value.err {
    color: var(--err);
    font-weight: 400;
  }

  .cell {
    width: 100%;
    height: 26px;
  }

  .actions,
  .nowrap {
    white-space: nowrap;
  }

  .chev {
    display: inline-flex;
    transition: transform 0.12s;
  }

  .chev.open {
    transform: rotate(90deg);
  }

  .elements td {
    background: var(--bg-elev2);
  }

  .elements-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
    gap: 6px 18px;
    padding: 6px 0;
  }

  .element {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .element > .mono:nth-child(2) {
    min-width: 70px;
  }
</style>
