<script lang="ts" module>
  export interface Command {
    id: string;
    title: string;
    group: "Action" | "View" | "Help";
    keywords?: string;
    icon?: string;
    enabled?: boolean;
    run: () => void;
  }

  /** Simple fuzzy score: all words of the query must appear; earlier and title matches rank higher. */
  export function score(command: Command, query: string): number {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return 1;
    const title = command.title.toLowerCase();
    const text = `${title} ${command.keywords ?? ""} ${command.group}`.toLowerCase();
    let total = 0;
    for (const word of words) {
      const at = text.indexOf(word);
      if (at < 0) return 0;
      total += title.includes(word) ? 10 - Math.min(9, title.indexOf(word) / 4) : 2;
    }
    return total;
  }
</script>

<script lang="ts">
  // Ctrl+K: actions, views and help topics.
  import { HELP, type HelpTopic } from "../lib/help";
  import Icon from "./Icon.svelte";
  import Modal from "./Modal.svelte";

  let { open = $bindable(false), commands }: { open?: boolean; commands: Command[] } = $props();

  let query = $state("");
  let active = $state(0);
  let topic = $state<HelpTopic | null>(null);
  let input: HTMLInputElement | undefined = $state();

  const all = $derived<Command[]>([
    ...commands,
    ...HELP.map((h) => ({ id: `help:${h.id}`, title: h.title, group: "Help" as const, icon: "info",
      keywords: `${h.keywords} ${h.body.join(" ")}`,
      run: () => (topic = h) })),
  ]);
  const results = $derived(all.filter((c) => c.enabled !== false)
    .map((c) => ({ c, s: score(c, query) })).filter((r) => r.s > 0)
    .sort((a, b) => (query ? b.s - a.s : 0)).map((r) => r.c));

  $effect(() => {
    if (open) {
      query = "";
      active = 0;
      setTimeout(() => input?.focus(), 0);
    }
  });

  $effect(() => {
    void query;
    active = 0;
  });

  function execute(command: Command) {
    if (command.group !== "Help") open = false;
    command.run();
  }

  function keydown(event: KeyboardEvent) {
    if (event.key === "ArrowDown") {
      active = Math.min(results.length - 1, active + 1);
      event.preventDefault();
    } else if (event.key === "ArrowUp") {
      active = Math.max(0, active - 1);
      event.preventDefault();
    } else if (event.key === "Enter" && results[active]) {
      execute(results[active]);
      event.preventDefault();
    }
    document.getElementById(`cmd-${active}`)?.scrollIntoView({ block: "nearest" });
  }
</script>

{#if open && !topic}
  <Modal title="Actions and help" onclose={() => (open = false)} width={600}>
    <div class="search">
      <Icon name="search" />
      <input bind:this={input} bind:value={query} onkeydown={keydown} placeholder="Type an action or a question, e.g. dark, capture, write scaled"
        spellcheck="false" autocomplete="off" />
    </div>
    <div class="list" role="listbox">
      {#each results as command, i (command.id)}
        <!-- svelte-ignore a11y_click_events_have_key_events -->
        <div id="cmd-{i}" class="item" class:active={i === active} role="option" aria-selected={i === active} tabindex="-1"
          onclick={() => execute(command)} onmouseenter={() => (active = i)}>
          <Icon name={command.icon ?? "chevron"} size={15} />
          <span class="grow">{command.title}</span>
          <span class="group dim">{command.group}</span>
        </div>
      {/each}
      {#if !results.length}<div class="dim pad">Nothing found.</div>{/if}
    </div>
    <div class="row dim hint"><span><kbd>↑</kbd> <kbd>↓</kbd> move</span><span><kbd>Enter</kbd> run</span>
      <span><kbd>Esc</kbd> close</span></div>
  </Modal>
{/if}

{#if topic}
  <Modal title={topic.title} onclose={() => { topic = null; open = false; }} width={560}>
    {#each topic.body as paragraph, i (i)}<p class="para">{paragraph}</p>{/each}
    {#snippet footer()}
      <button onclick={() => { topic = null; setTimeout(() => input?.focus(), 0); }}><Icon name="search" size={14} /> Back</button>
      <button class="primary" onclick={() => { topic = null; open = false; }}>Close</button>
    {/snippet}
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
    max-height: 52vh;
    overflow: auto;
  }

  .item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 7px 10px;
    border-radius: 6px;
    cursor: pointer;
  }

  .item.active {
    background: var(--bg-hover);
  }

  .group {
    font-size: 11.5px;
  }

  .pad {
    padding: 10px;
  }

  .hint {
    font-size: 12px;
    gap: 14px;
  }

  .para {
    margin: 0;
    line-height: 1.5;
  }
</style>
