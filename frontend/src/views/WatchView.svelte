<script lang="ts">
  import EditableValue from "../components/EditableValue.svelte";
  import Icon from "../components/Icon.svelte";
  import { api, errorText } from "../lib/api";
  import { describe, enumName } from "../lib/describe.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { app, formatValue, toast, valueKey } from "../lib/state.svelte";
  import type { WatchItem } from "../lib/types";

  let { compact = false }: { compact?: boolean } = $props();

  const PERIODS = [0.05, 0.1, 0.25, 0.5, 1, 2, 5];
  let expanded = $state<Record<string, boolean>>({});
  let details = $state(false);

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

  function rawText(item: WatchItem) {
    const row = app.watchValues[valueKey(item.name, item.sfr)];
    if (!row || row.raw === null || row.raw === undefined) return "–";
    const d = describe(item.name, item.sfr);
    const label = enumName(d, row.raw);
    if (label) return `${label} (${row.raw})`;
    if (typeof row.raw === "number" && d?.integer) return `${row.raw} (0x${(row.raw >>> 0).toString(16).toUpperCase()})`;
    return formatValue(row.raw);
  }

  const connected = $derived(!!app.status?.connected);
  const showDetails = $derived(!compact || details);
</script>

<div class="page" class:compact>
  <div class="toolbar row">
    {#if compact}<h3>Watch</h3>{:else}<h2>Watch</h2>{/if}
    <span class="dim small">{app.watchList.items.length} variables{connected ? " · click a value to write it" : ""}</span>
    <span class="grow"></span>
    {#if compact}
      <button class="small" class:active={details} onclick={() => (details = !details)} title="Type, raw value, unit, scaling, offset">Details</button>
    {/if}
    <label class="row dim small">every
      <select value={app.watchList.period_s} onchange={(e) => setPeriod(Number(e.currentTarget.value))}>
        {#each PERIODS as p (p)}<option value={p}>{p < 1 ? `${p * 1000} ms` : `${p} s`}</option>{/each}
      </select>
    </label>
    <button class:small={compact} onclick={readNow} disabled={!connected} title="Read every variable now, also the ones not live"><Icon name="refresh" size={14} /> Read</button>
    <button class="primary" class:small={compact} onclick={add}><Icon name="plus" size={14} /> Add</button>
  </div>

  {#if app.watchList.items.length}
    <div class="card table">
      <table class="grid">
        <thead>
          <tr><th style="width:44px">Live</th><th>Name</th><th>Value</th>
            {#if showDetails}<th>Raw</th><th style="width:64px">Unit</th><th style="width:120px">Scaling</th><th style="width:120px">Offset</th>{/if}
            <th style="width:112px"></th></tr>
        </thead>
        <tbody>
          {#each app.watchList.items as item, i (valueKey(item.name, item.sfr))}
            {@const d = describe(item.name, item.sfr)}
            {@const key = valueKey(item.name, item.sfr)}
            {@const row = app.watchValues[key]}
            <tr>
              <td><label class="switch"><input type="checkbox" checked={item.live} onchange={(e) => update(item, { live: e.currentTarget.checked })} /><span></span></label></td>
              <td class="mono name">
                {#if d?.kind === "array"}
                  <button class="ghost small icon" onclick={() => (expanded[key] = !expanded[key])} title="Elements">
                    <span class="chev" class:open={expanded[key]}><Icon name="chevron" size={13} /></span></button>
                {/if}
                {item.name}
                {#if item.sfr}<span class="badge tag">SFR</span>{/if}
                {#if d && showDetails}<span class="dim type">{d.type}{d.bit_size ? ` : ${d.bit_size}` : ""}{d.array_size ? `[${d.array_size}]` : ""}</span>{/if}
              </td>
              <td>
                {#if d?.kind === "array"}
                  <span class="mono dim">{Array.isArray(row?.raw) ? `${row.raw.length} elements` : "–"}</span>
                {:else}
                  <EditableValue name={item.name} sfr={item.sfr} raw={row?.raw} description={d} scaling={item.scaling}
                    offset={item.offset} unit={item.unit} error={row?.error ?? null} editable={connected} />
                {/if}
              </td>
              {#if showDetails}
                <td class="mono dim nowrap">{d?.kind === "array" ? "" : rawText(item)}</td>
                <td><input class="cell unit" maxlength="12" value={item.unit} onchange={(e) => update(item, { unit: e.currentTarget.value })} placeholder="–" /></td>
                <td><input class="cell" type="number" step="any" value={item.scaling} onchange={(e) => update(item, { scaling: Number(e.currentTarget.value) })} /></td>
                <td><input class="cell" type="number" step="any" value={item.offset} onchange={(e) => update(item, { offset: Number(e.currentTarget.value) })} /></td>
              {/if}
              <td class="actions">
                <button class="ghost small icon" onclick={() => move(i, -1)} title="Move up"><Icon name="up" size={16} /></button>
                <button class="ghost small icon" onclick={() => move(i, 1)} title="Move down"><Icon name="down" size={16} /></button>
                <button class="ghost small icon danger" onclick={() => remove(item)} title="Remove"><Icon name="trash" size={16} /></button>
              </td>
            </tr>
            {#if d?.kind === "array" && expanded[key]}
              <tr class="elements"><td></td><td colspan={showDetails ? 7 : 3}>
                <div class="elements-grid">
                  {#each Array.isArray(row?.raw) ? row.raw : [] as v, index (index)}
                    <div class="element">
                      <span class="dim mono">[{index}]</span>
                      <EditableValue name={`${item.name}[${index}]`} sfr={item.sfr} raw={v}
                        description={{ ...d, kind: d.integer ? "int" : "float", array_size: 0 }} scaling={item.scaling}
                        offset={item.offset} editable={connected} />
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
      <Icon name="eye" size={compact ? 24 : 32} />
      <div>The watch list is empty. Press <b>Add</b> to search the variables of the firmware.</div>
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

  .page.compact {
    padding: 10px 12px;
    gap: 8px;
    height: 100%;
    min-height: 0;
  }

  .compact .table {
    flex: 1;
    min-height: 0;
  }

  .compact .empty {
    padding: 16px;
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

  .cell {
    width: 100%;
    height: 26px;
  }

  .actions,
  .nowrap {
    white-space: nowrap;
  }

  /* row actions: a bit larger targets than the other small buttons */
  .actions :global(button.icon) {
    width: 30px;
    height: 28px;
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
    grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
    gap: 4px 18px;
    padding: 6px 0;
  }

  @media (max-width: 760px) {
    .page {
      padding: 8px;
    }

    .toolbar {
      flex-wrap: wrap;
      gap: 6px;
    }

    .type {
      display: none;
    }

    .name {
      white-space: normal;
      word-break: break-all;
    }
  }

  .element {
    display: flex;
    align-items: center;
    gap: 8px;
  }
</style>
