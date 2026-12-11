<script lang="ts">
  // Restore / reset button: writes back every value changed since Read/write was switched on, then the
  // dashboard is read only. Shows how many values would be restored.
  import Icon from "../../components/Icon.svelte";
  import { changedCount, restoreValues } from "../restore";

  let { title, props, enabled }: { title: string; props: Record<string, any>; enabled: boolean } = $props();

  const n = $derived(changedCount());
</script>

<div class="wrap">
  <button class="reset" disabled={!enabled || !n} style:--btn={props.color || "var(--warn)"}
    onclick={() => restoreValues(props.confirm !== false)}
    title={n ? `Write back the ${n} value${n === 1 ? "" : "s"} changed since Read/write was switched on` : "Nothing to restore"}>
    <Icon name="history" size={16} /> {props.text || title}{#if n && props.show_count !== false}<span class="count">{n}</span>{/if}
  </button>
</div>

<style>
  .wrap {
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 0;
  }

  .reset {
    width: 100%;
    height: 100%;
    max-height: 72px;
    min-height: 36px;
    gap: 6px;
    font-weight: 650;
    font-size: 15px;
    border: 2px solid var(--btn);
    border-radius: 10px;
    background: color-mix(in srgb, var(--btn) 12%, transparent);
  }

  .reset:active:not(:disabled) {
    background: var(--btn);
    color: #111;
  }

  .count {
    min-width: 18px;
    padding: 0 5px;
    border-radius: 9px;
    background: var(--btn);
    color: #111;
    font-size: 11px;
    line-height: 18px;
  }
</style>
