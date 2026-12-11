<script lang="ts">
  // Scope control: Single / Run / Stop, trigger on/off, source, level, edge and the sample factor.
  // The channels themselves are set in the Scope view (or saved with the dashboard file).
  import Icon from "../../components/Icon.svelte";
  import { api, errorText } from "../../lib/api";
  import { app, toast } from "../../lib/state.svelte";
  import type { ScopeConfig } from "../../lib/types";

  let { props, enabled }: { props: Record<string, any>; enabled: boolean } = $props();

  const config = $derived(app.scope?.config);
  const running = $derived(!!app.scope && app.scope.state !== "idle");
  const ready = $derived(enabled && !!app.status?.connected && !!config?.channels.length);

  async function change(update: (c: ScopeConfig) => void) {
    if (!config) return;
    const next: ScopeConfig = JSON.parse(JSON.stringify(config));
    update(next);
    try {
      await api.put("/api/scope/config", next);
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function start(single: boolean) {
    await api.post("/api/scope/start", { single }).catch((e) => toast(errorText(e), "error"));
  }

  async function stop() {
    await api.post("/api/scope/stop").catch((e) => toast(errorText(e), "error"));
  }
</script>

<div class="ctl">
  <div class="row">
    <button class="grow" onclick={() => start(true)} disabled={!ready || running}><Icon name="single" size={14} /> Single</button>
    {#if running}
      <button class="grow primary" onclick={stop} disabled={!enabled}><Icon name="stop" size={14} /> Stop</button>
    {:else}
      <button class="grow primary" onclick={() => start(false)} disabled={!ready}><Icon name="play" size={14} /> Run</button>
    {/if}
  </div>
  {#if !config?.channels.length}
    <div class="dim small">No scope channels: add them in the Scope view.</div>
  {:else}
    {#if props.show_trigger !== false}
      <div class="row">
        <label class="row grow small"><span class="switch"><input type="checkbox" checked={config.trigger.enabled} disabled={!enabled}
          onchange={(e) => change((c) => (c.trigger.enabled = e.currentTarget.checked))} /><span></span></span> Trigger</label>
        <div class="segmented">
          <button class:on={config.trigger.edge === "rising"} disabled={!enabled || !config.trigger.enabled}
            onclick={() => change((c) => (c.trigger.edge = "rising"))} title="Rising edge">↗</button>
          <button class:on={config.trigger.edge === "falling"} disabled={!enabled || !config.trigger.enabled}
            onclick={() => change((c) => (c.trigger.edge = "falling"))} title="Falling edge">↘</button>
        </div>
      </div>
      <div class="row" class:off={!config.trigger.enabled}>
        <select class="grow" value={config.trigger.channel} disabled={!enabled || !config.trigger.enabled}
          onchange={(e) => change((c) => (c.trigger.channel = e.currentTarget.value))}>
          {#each config.channels as ch (ch.name)}<option value={ch.name}>{ch.name}</option>{/each}
        </select>
        <input type="number" step="any" value={config.trigger.level} disabled={!enabled || !config.trigger.enabled}
          onchange={(e) => change((c) => (c.trigger.level = Number(e.currentTarget.value)))} title="Trigger level" style="width:80px" />
      </div>
    {/if}
    {#if props.show_sampling !== false}
      <label class="row small dim">Sample factor
        <input type="number" min="1" step="1" value={config.sample_time} disabled={!enabled}
          onchange={(e) => change((c) => (c.sample_time = Math.max(1, Math.round(Number(e.currentTarget.value)))))} style="width:70px" />
        <span class="grow"></span>
        <span class="badge" class:ok={running}><span class="dot"></span>{app.scope?.state ?? "idle"}</span>
      </label>
    {/if}
  {/if}
</div>

<style>
  .ctl {
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 8px;
    min-height: 0;
  }

  .small {
    font-size: 12px;
  }

  .off {
    opacity: 0.5;
  }

  select,
  input {
    min-width: 0;
  }
</style>
