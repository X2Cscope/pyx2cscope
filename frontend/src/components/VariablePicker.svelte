<script lang="ts">
  import { api, errorText } from "../lib/api";
  import { closePicker, picker, type PickedVariable } from "../lib/picker.svelte";
  import { app } from "../lib/state.svelte";
  import Icon from "./Icon.svelte";
  import Modal from "./Modal.svelte";

  const LIMIT = 300;
  let query = $state("");
  let sfr = $state(false);
  let names = $state<string[]>([]);
  let total = $state(0);
  let error = $state("");
  let active = $state(0);
  let selected = $state<PickedVariable[]>([]);
  let input: HTMLInputElement | undefined = $state();
  let timer: ReturnType<typeof setTimeout> | undefined;
  let generation = 0;

  async function search() {
    const current = ++generation;
    try {
      const result = await api.get<{ names: string[]; total: number }>("/api/variables", { q: query, sfr, limit: LIMIT });
      if (current !== generation) return;
      names = result.names;
      total = result.total;
      error = "";
      active = 0;
    } catch (e) {
      error = errorText(e);
      names = [];
      total = 0;
    }
  }

  $effect(() => {
    if (!picker.open) return;
    void query;
    void sfr;
    clearTimeout(timer);
    timer = setTimeout(search, 120);
  });

  $effect(() => {
    if (picker.open) {
      selected = [];
      setTimeout(() => input?.focus(), 0);
    }
  });

  function isSelected(name: string) {
    return selected.some((s) => s.name === name && s.sfr === sfr);
  }

  function toggle(name: string) {
    if (isSelected(name)) selected = selected.filter((s) => !(s.name === name && s.sfr === sfr));
    else if (!picker.max || selected.length < picker.max) selected = [...selected, { name, sfr }];
  }

  function choose(name: string, event?: MouseEvent | KeyboardEvent) {
    if (picker.multiple && (event?.ctrlKey || event?.metaKey || event?.shiftKey)) {
      toggle(name);
      return;
    }
    if (picker.multiple && selected.length) {
      if (!isSelected(name)) toggle(name);
      closePicker(selected);
      return;
    }
    closePicker([{ name, sfr }]);
  }

  function keydown(event: KeyboardEvent) {
    if (event.key === "ArrowDown") {
      active = Math.min(names.length - 1, active + 1);
      event.preventDefault();
      document.getElementById(`pick-${active}`)?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "ArrowUp") {
      active = Math.max(0, active - 1);
      event.preventDefault();
      document.getElementById(`pick-${active}`)?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && names[active]) {
      choose(names[active], event);
      event.preventDefault();
    } else if (event.key === " " && picker.multiple && event.ctrlKey && names[active]) {
      toggle(names[active]);
      event.preventDefault();
    }
  }
</script>

{#if picker.open}
  <Modal title={picker.title} onclose={() => closePicker([])} width={620}>
    <div class="row">
      <div class="search grow">
        <Icon name="search" />
        <input bind:this={input} bind:value={query} onkeydown={keydown} placeholder="Type part of the name, e.g. motor.speed"
          spellcheck="false" autocomplete="off" />
      </div>
      <div class="segmented">
        <button class:on={!sfr} onclick={() => (sfr = false)}>Variables</button>
        <button class:on={sfr} onclick={() => (sfr = true)} title="Special function registers">SFRs</button>
      </div>
    </div>
    {#if !app.status?.connected}
      <div class="dim">Not connected: connect to search the variables of the firmware.</div>
    {:else if error}
      <div class="err">{error}</div>
    {/if}
    <div class="list" role="listbox">
      {#each names as name, i (name)}
        <!-- svelte-ignore a11y_click_events_have_key_events -->
        <div id="pick-{i}" class="item mono" class:active={i === active} class:sel={isSelected(name)} role="option"
          aria-selected={i === active} tabindex="-1" onclick={(e) => choose(name, e)} onmouseenter={() => (active = i)}>
          {#if picker.multiple}
            <input type="checkbox" checked={isSelected(name)} onclick={(e) => { e.stopPropagation(); toggle(name); }} />
          {/if}
          <span>{name}</span>
        </div>
      {/each}
      {#if total > names.length}
        <div class="more dim">… {total - names.length} more matches, type more of the name to narrow the list</div>
      {/if}
      {#if app.status?.connected && !names.length && !error}
        <div class="more dim">No match.</div>
      {/if}
    </div>
    <div class="row dim hint">
      <span><kbd>↑</kbd> <kbd>↓</kbd> move</span>
      <span><kbd>Enter</kbd> add</span>
      {#if picker.multiple}<span><kbd>Ctrl</kbd>+click select several</span>{/if}
      <span class="grow"></span>
      {#if picker.multiple && selected.length}
        <button class="primary small" onclick={() => closePicker(selected)}>Add {selected.length}</button>
      {/if}
    </div>
  </Modal>
{/if}

<style>
  .search {
    display: flex;
    align-items: center;
    gap: 8px;
    padding-left: 10px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
  }

  .search input {
    border: 0;
    flex: 1;
    padding-left: 0;
    background: transparent;
  }

  .list {
    height: 46vh;
    overflow: auto;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
  }

  .item {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 5px 10px;
    cursor: pointer;
  }

  .item.active {
    background: var(--bg-hover);
  }

  .item.sel {
    color: var(--info);
  }

  .more {
    padding: 8px 10px;
    font-size: 12.5px;
  }

  .hint {
    font-size: 12px;
    gap: 14px;
  }

  .err {
    color: var(--err);
  }
</style>
