<script lang="ts">
  // Data logger: start, pause and stop the CSV logging of the backend; shows file, samples and errors.
  import Icon from "../../components/Icon.svelte";
  import { api, errorText } from "../../lib/api";
  import { basename } from "../../lib/files.svelte";
  import { app, toast } from "../../lib/state.svelte";
  import type { Widget } from "../../lib/types";

  let { widget, enabled }: { widget: Widget; enabled: boolean } = $props();

  const status = $derived(app.dashboard?.loggers?.[widget.id]);
  const running = $derived(!!status?.running);
  const paused = $derived(!!status?.paused);
  const count = $derived(widget.vars.length || "all");

  async function call(action: "start" | "stop" | "pause", query?: Record<string, boolean>) {
    try {
      await api.post(`/api/dashboard/logger/${widget.id}/${action}`, {}, query);
    } catch (e) {
      toast(`${widget.label || "Logger"}: ${errorText(e)}`, "error");
    }
  }

  function elapsed(started: number | null | undefined) {
    if (!started) return "";
    const s = Math.max(0, Math.round(Date.now() / 1000 - started));
    return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${(s / 3600).toFixed(1)} h`;
  }
</script>

<div class="logger">
  <div class="status" class:ok={running && !paused} class:warn={paused} class:err={!!status?.error && !running}>
    <span class="dot"></span>
    {#if running}{paused ? "paused" : "logging"} · {status?.samples} samples{#if status?.skipped} · {status.skipped} skipped{/if}
    {:else if status?.error}{status.error}
    {:else if status?.samples}stopped · {status.samples} samples
    {:else}idle · {count} variables, every {widget.props.sample_ms ?? 100} ms{/if}
  </div>
  <div class="file dim mono" title={status?.path || widget.props.file}>
    {basename(status?.path || widget.props.file || "") || "no file chosen"}{#if running} · {elapsed(status?.started)}{/if}
  </div>
  <div class="row buttons">
    {#if running}
      <button class="danger grow" onclick={() => call("stop")}><Icon name="stop" size={14} /> Stop</button>
      <button class="grow" onclick={() => call("pause", { paused: !paused })}>{paused ? "Resume" : "Pause"}</button>
    {:else}
      <button class="primary grow" onclick={() => call("start")} disabled={!enabled || !widget.props.file || !app.status?.connected}
        title={widget.props.file ? "Start logging" : "Choose the CSV file in the settings"}>
        <Icon name="play" size={14} /> Start</button>
    {/if}
  </div>
</div>

<style>
  .logger {
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 6px;
    min-height: 0;
  }

  .status {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    font-weight: 600;
    color: var(--text-dim);
  }

  .dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: currentColor;
    flex: none;
  }

  .status.ok {
    color: var(--ok);
  }

  .status.warn {
    color: var(--warn);
  }

  .status.err {
    color: var(--err);
  }

  .file {
    font-size: 11.5px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .buttons {
    gap: 6px;
  }
</style>
