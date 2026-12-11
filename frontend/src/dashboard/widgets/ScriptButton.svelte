<script lang="ts">
  // Script button: runs a Python script on the computer that runs pyX2Cscope (as in the Script view).
  // "Start only" or "Start / Stop"; one script runs at a time; needs Read/write (scripts can write variables).
  import Icon from "../../components/Icon.svelte";
  import { api, errorText } from "../../lib/api";
  import { basename } from "../../lib/files.svelte";
  import { app, toast } from "../../lib/state.svelte";
  import type { Widget } from "../../lib/types";

  let { widget, enabled }: { widget: Widget; enabled: boolean } = $props();

  const p = $derived(widget.props);
  const path = $derived(String(p.path || ""));
  const same = (a: string | null | undefined, b: string) => !!a && !!b && a.replace(/\\/g, "/").toLowerCase() === b.replace(/\\/g, "/").toLowerCase();
  const mine = $derived(same(app.script?.path, path));
  const running = $derived(!!app.script?.running && mine);
  const other = $derived(!!app.script?.running && !mine);
  const lastLine = $derived.by(() => {
    if (!mine) return "";
    const lines = app.scriptOutput.trimEnd().split("\n");
    return lines[lines.length - 1] ?? "";
  });
  const exit = $derived(mine && !running ? app.script?.exit_code : null);
  let busy = $state(false);

  async function start() {
    if (p.confirm && !confirm(`Run the script ${basename(path)}?`)) return;
    busy = true;
    try {
      app.scriptOutput = "";
      await api.post(`/api/dashboard/script/${widget.id}/start`);
    } catch (e) {
      toast(`${widget.label || basename(path)}: ${errorText(e)}`, "error");
    } finally {
      busy = false;
    }
  }

  async function stop() {
    await api.post(`/api/dashboard/script/${widget.id}/stop`).catch((e) => toast(errorText(e), "error"));
  }
</script>

<div class="wrap">
  {#if running && p.mode !== "start"}
    <button class="run stop" onclick={stop} style:--btn="var(--err)"><Icon name="stop" size={15} /> {p.stop_text || "Stop"}</button>
  {:else}
    <button class="run" class:active={running} onclick={start} disabled={!enabled || !path || running || other || busy}
      style:--btn={p.color || "var(--accent)"}
      title={!path ? "Choose the script in the settings" : other ? "Another script is running" : !enabled ? "Switch the dashboard to Read/write to run scripts" : basename(path)}>
      <Icon name={running ? "clock" : "play"} size={15} /> {running ? "running…" : p.text || "Start"}
    </button>
  {/if}
  {#if p.show_output !== false && (lastLine || exit !== null && exit !== undefined)}
    <div class="out mono" title={lastLine}>
      {#if exit !== null && exit !== undefined}<span class="badge" class:ok={exit === 0} class:err={exit !== 0}>exit {exit}</span>{/if}
      <span class="line">{lastLine}</span>
    </div>
  {/if}
</div>

<style>
  .wrap {
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 4px;
    min-height: 0;
  }

  .run {
    width: 100%;
    flex: 1;
    max-height: 64px;
    min-height: 34px;
    gap: 6px;
    font-weight: 650;
    border: 2px solid var(--btn);
    border-radius: 10px;
    background: color-mix(in srgb, var(--btn) 12%, transparent);
  }

  .run.active,
  .run.stop {
    background: var(--btn);
    color: #111;
  }

  .out {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    color: var(--text-dim);
    min-width: 0;
  }

  .line {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .badge {
    height: 16px;
    font-size: 10px;
    flex: none;
  }
</style>
