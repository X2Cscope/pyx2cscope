<script lang="ts">
  import { app } from "../lib/state.svelte";
  import Icon from "./Icon.svelte";

  function close(id: number) {
    const index = app.toasts.findIndex((t) => t.id === id);
    if (index >= 0) app.toasts.splice(index, 1);
  }
</script>

<div class="toasts">
  {#each app.toasts as t (t.id)}
    <div class="toast {t.kind}">
      <Icon name={t.kind === "error" ? "alert" : "info"} />
      <span class="grow">{t.text}</span>
      <button class="ghost small icon" onclick={() => close(t.id)} aria-label="Close"><Icon name="x" size={14} /></button>
    </div>
  {/each}
</div>

<style>
  .toasts {
    position: fixed;
    right: 16px;
    bottom: 16px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    z-index: 100;
    max-width: 440px;
  }

  .toast {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    padding: 10px 10px 10px 12px;
    border-radius: var(--radius);
    background: var(--bg-elev2);
    border: 1px solid var(--border);
    box-shadow: var(--shadow);
    animation: in 0.15s ease-out;
  }

  .toast.error {
    border-color: var(--err);
  }

  .toast.error :global(svg:first-child) {
    color: var(--err);
  }

  .toast.success :global(svg:first-child) {
    color: var(--ok);
  }

  @keyframes in {
    from {
      transform: translateY(8px);
      opacity: 0;
    }
  }
</style>
