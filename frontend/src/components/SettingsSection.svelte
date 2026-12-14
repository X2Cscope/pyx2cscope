<script lang="ts" module>
  // Sections opened in this run of the app stay open when the user comes back to Settings;
  // at the next start every section is closed again.
  const opened = new Set<string>();
</script>

<script lang="ts">
  // A section of the Settings view that opens and closes with a click on its title (closed by default).
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";

  let { id, title, extra, children }: { id: string; title: string; extra?: Snippet; children: Snippet } = $props();
  // svelte-ignore state_referenced_locally
  let open = $state(opened.has(id));     // the id of a section never changes

  function toggle() {
    open = !open;
    if (open) opened.add(id);
    else opened.delete(id);
  }
</script>

<section class="card col" class:open>
  <div class="head row">
    <button class="title grow" onclick={toggle} aria-expanded={open} title={open ? "Close" : "Open"}>
      <span class="chev"><Icon name="chevron" size={16} /></span>
      <h2>{title}</h2>
    </button>
    {#if extra}{@render extra()}{/if}
  </div>
  {#if open}{@render children()}{/if}
</section>

<style>
  .card {
    gap: 12px;
  }

  .head {
    align-items: center;
  }

  .title {
    display: flex;
    align-items: center;
    justify-content: flex-start;
    gap: 8px;
    padding: 0;
    border: 0;
    background: none;
    color: inherit;
    text-align: left;
    cursor: pointer;
    height: auto;
  }

  .title h2 {
    margin: 0;
  }

  .chev {
    display: inline-flex;
    transition: transform 0.15s;
  }

  .open .chev {
    transform: rotate(90deg);
  }
</style>
