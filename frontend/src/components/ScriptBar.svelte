<script lang="ts">
  // Run and stop a script file from any screen; the Script view is for editing.
  import { api, errorText } from "../lib/api";
  import { app, scriptUi, toast } from "../lib/state.svelte";
  import Icon from "./Icon.svelte";
  import ScriptSelect from "./ScriptSelect.svelte";

  let { onedit }: { onedit?: () => void } = $props();
  let open = $state(false);
  let output: HTMLPreElement | undefined = $state();

  // the running script, else the script of the session (none if the session has none)
  const path = $derived((app.script?.running ? app.script.path : app.script?.session_script) || "");
  const running = $derived(!!app.script?.running);
  const lastLine = $derived.by(() => {
    const lines = app.scriptOutput.trimEnd().split("\n");
    return lines[lines.length - 1] ?? "";
  });

  async function choose(file: string) {
    try {
      await api.get("/api/script/file", { path: file });   // remembers it as the script of the session
      app.script = { ...(app.script ?? { running: false, path: null, exit_code: null }), session_script: file, path: file };
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function run() {
    if (!path) return toast("Choose a script first", "error");
    try {
      app.scriptOutput = "";
      await api.post("/api/script/run", { path });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function stop() {
    await api.post("/api/script/stop").catch((e) => toast(errorText(e), "error"));
  }

  $effect(() => {
    void app.scriptOutput;
    if (open) requestAnimationFrame(() => output && (output.scrollTop = output.scrollHeight));
  });
</script>

<div class="bar">
  <div class="row">
    <Icon name="code" />
    <ScriptSelect value={path} onchange={choose} disabled={running} />
    {#if running}
      <button class="small primary" onclick={stop}><Icon name="stop" size={13} /> Stop</button>
      <span class="badge ok"><span class="dot"></span>running</span>
    {:else}
      <button class="small primary" onclick={run} title="Runs the saved file"><Icon name="play" size={13} /> Run</button>
      {#if app.script?.exit_code !== null && app.script?.exit_code !== undefined}
        <span class="badge" class:ok={app.script.exit_code === 0} class:err={app.script.exit_code !== 0}>exit {app.script.exit_code}</span>
      {/if}
    {/if}
    <button class="ghost small last mono grow" onclick={() => (open = !open)} title="Show the output">{lastLine}</button>
    {#if onedit}<button class="ghost small" onclick={() => { scriptUi.editorOpen = true; onedit(); }} title="Edit in the Script view"><Icon name="edit" size={13} /> Edit</button>{/if}
  </div>
  {#if open}<pre class="out mono" bind:this={output}>{app.scriptOutput || "No output yet."}</pre>{/if}
</div>

<style>
  .bar {
    border: 1px solid var(--border);
    border-radius: var(--radius);
    background: var(--bg-elev);
    padding: 4px 8px;
  }

  .row {
    gap: 6px;
  }

  .last {
    justify-content: flex-start;
    color: var(--text-dim);
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }

  .out {
    margin: 6px 0 2px;
    max-height: 180px;
    overflow: auto;
    padding: 8px 10px;
    background: var(--bg);
    border-radius: 6px;
    white-space: pre-wrap;
  }
</style>
