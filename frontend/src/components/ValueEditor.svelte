<script lang="ts">
  // Write control chosen from the variable type: toggle (bool / 1-bit), select (enum), number field otherwise.
  import { api, errorText } from "../lib/api";
  import { toast } from "../lib/state.svelte";
  import type { VariableDescription } from "../lib/types";
  import Icon from "./Icon.svelte";

  let { name, sfr, current, description, onwritten }: {
    name: string; sfr: boolean; current: any; description: VariableDescription | null; onwritten?: () => void;
  } = $props();

  let text = $state("");
  let busy = $state(false);

  async function write(value: number) {
    busy = true;
    try {
      await api.post("/api/write", { name, sfr, value });
      onwritten?.();
    } catch (e) {
      toast(`${name}: ${errorText(e)}`, "error");
    } finally {
      busy = false;
    }
  }

  function submit() {
    const trimmed = text.trim();
    if (!trimmed) return;
    const value = /^0x[0-9a-f]+$/i.test(trimmed) ? parseInt(trimmed, 16) : /^0b[01]+$/i.test(trimmed)
      ? parseInt(trimmed.slice(2), 2) : Number(trimmed);
    if (Number.isNaN(value)) {
      toast(`${trimmed} is not a number`, "error");
      return;
    }
    write(value).then(() => (text = ""));
  }

  const kind = $derived(description?.kind ?? "int");
  const range = $derived(description && description.minimum !== null && description.maximum !== null
    ? `${description.minimum} … ${description.maximum}` : "");
</script>

{#if kind === "bool"}
  <label class="switch" title="Write 0 / 1">
    <input type="checkbox" checked={!!current} disabled={busy} onchange={(e) => write(e.currentTarget.checked ? 1 : 0)} />
    <span></span>
  </label>
{:else if kind === "enum" && description}
  <select value={current} disabled={busy} onchange={(e) => write(Number(e.currentTarget.value))}>
    {#each Object.entries(description.enum) as [label, v] (label)}<option value={v}>{label} ({v})</option>{/each}
  </select>
{:else if kind === "array"}
  <span class="dim">expand to edit</span>
{:else}
  <form class="row editor" onsubmit={(e) => { e.preventDefault(); submit(); }}>
    <input bind:value={text} placeholder={range || "value"} title={range ? `Range ${range}; hex 0x.. or binary 0b.. accepted` : ""}
      disabled={busy} />
    <button class="small icon" type="submit" disabled={busy || !text.trim()} title="Write"><Icon name="chevron" size={14} /></button>
  </form>
{/if}

<style>
  .editor {
    gap: 4px;
  }

  .editor input {
    width: 120px;
    height: 26px;
  }

  select {
    height: 26px;
  }
</style>
