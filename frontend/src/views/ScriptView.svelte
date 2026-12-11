<script lang="ts">
  import Icon from "../components/Icon.svelte";
  import ScriptSelect from "../components/ScriptSelect.svelte";
  import { api, errorText } from "../lib/api";
  import { basename, dirname, pickFile } from "../lib/files.svelte";
  import { app, scriptUi, toast } from "../lib/state.svelte";

  let path = $state("");
  let source = $state("");
  let saved = $state("");
  let editor: HTMLTextAreaElement | undefined = $state();
  let gutter: HTMLDivElement | undefined = $state();
  let output: HTMLPreElement | undefined = $state();
  let loadedSessionScript = "";

  // open the script of the session once it is known; a session without a script closes the editor's file
  $effect(() => {
    if (!app.script) return;
    const sessionScript = app.script.session_script ?? "";
    if (sessionScript === loadedSessionScript || source !== saved) return;
    loadedSessionScript = sessionScript;
    if (!sessionScript) {
      path = "";
      source = saved = "";
    } else if (sessionScript !== path) {
      load(sessionScript, true);
    }
  });

  async function load(file: string, quiet = false) {
    try {
      const result = await api.get("/api/script/file", { path: file });
      path = result.path;
      source = saved = result.source;
    } catch (e) {
      if (!quiet) toast(errorText(e), "error");
    }
  }

  async function select(file: string) {
    if (file === path) return;
    if (dirty() && !confirm("Discard the unsaved changes?")) return;
    await load(file);
  }

  async function newFile() {
    if (dirty() && !confirm("Discard the unsaved changes?")) return;
    try {
      const template = await api.get("/api/script/template");
      source = template.source;
    } catch {
      source = "";
    }
    path = "";
    saved = "";
  }

  async function save(as = false): Promise<boolean> {
    let target = path;
    if (as || !target) {
      const file = await pickFile("save", "script", { title: "Save script", filename: basename(path) || "my_script.py",
        directory: dirname(path || app.status?.params.elf_file || "") });
      if (!file) return false;
      target = file.toLowerCase().endsWith(".py") ? file : `${file}.py`;
    }
    try {
      const result = await api.put("/api/script/file", { path: target, source });
      path = result.path;
      saved = source;
      return true;
    } catch (e) {
      toast(errorText(e), "error");
      return false;
    }
  }

  async function run() {
    if (!path && !(await save())) return;
    try {
      app.scriptOutput = "";
      await api.post("/api/script/run", { path, source });
      saved = source;
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function stop() {
    await api.post("/api/script/stop").catch((e) => toast(errorText(e), "error"));
  }

  function dirty() {
    return source !== saved;
  }

  function keydown(event: KeyboardEvent) {
    const target = event.target as HTMLTextAreaElement;
    if (event.key === "Tab") {
      event.preventDefault();
      const start = target.selectionStart;
      const end = target.selectionEnd;
      if (event.shiftKey) {
        const lineStart = source.lastIndexOf("\n", start - 1) + 1;
        if (source.slice(lineStart, lineStart + 4) === "    ") {
          source = source.slice(0, lineStart) + source.slice(lineStart + 4);
          requestAnimationFrame(() => target.setSelectionRange(Math.max(lineStart, start - 4), Math.max(lineStart, end - 4)));
        }
      } else {
        source = source.slice(0, start) + "    " + source.slice(end);
        requestAnimationFrame(() => target.setSelectionRange(start + 4, start + 4));
      }
    } else if (event.key === "Enter" && !event.ctrlKey) {
      // keep the indentation of the line
      const start = target.selectionStart;
      const lineStart = source.lastIndexOf("\n", start - 1) + 1;
      const indent = /^\s*/.exec(source.slice(lineStart, start))?.[0] ?? "";
      const extra = source.slice(lineStart, start).trimEnd().endsWith(":") ? "    " : "";
      event.preventDefault();
      source = source.slice(0, start) + "\n" + indent + extra + source.slice(target.selectionEnd);
      const caret = start + 1 + indent.length + extra.length;
      requestAnimationFrame(() => target.setSelectionRange(caret, caret));
    }
  }

  function globalKeys(event: KeyboardEvent) {
    if (!editor || editor.offsetParent === null) return;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      save();
    } else if (event.key === "F5" || ((event.ctrlKey || event.metaKey) && event.key === "Enter")) {
      event.preventDefault();
      if (!app.script?.running) run();
    }
  }

  $effect(() => {
    void app.scriptOutput;
    requestAnimationFrame(() => output && (output.scrollTop = output.scrollHeight));
  });

  const lines = $derived(source.split("\n").length);
  const running = $derived(!!app.script?.running);
</script>

<svelte:window onkeydown={globalKeys} />

<div class="layout col">
  <div class="toolbar row">
    <h2>Script</h2>
    <ScriptSelect value={path} onchange={select} disabled={running} />
    {#if !path && source}<span class="dim">unsaved script</span>{/if}
    {#if dirty()}<span class="badge warn" title="Changes not saved yet">modified</span>{/if}
    <button class="small" class:active={scriptUi.editorOpen} onclick={() => (scriptUi.editorOpen = !scriptUi.editorOpen)}
      title="Show or hide the code"><Icon name="edit" size={14} /> {scriptUi.editorOpen ? "Hide code" : "Edit code"}</button>
    <span class="grow"></span>
    <button onclick={() => { newFile(); scriptUi.editorOpen = true; }} disabled={running}><Icon name="file" /> New</button>
    <button onclick={() => save(false)} title="Ctrl+S"><Icon name="save" /> Save</button>
    <button onclick={() => save(true)}>Save as…</button>
    {#if running}
      <button class="primary" onclick={stop}><Icon name="stop" /> Stop</button>
    {:else}
      <button class="primary" onclick={run} disabled={!source.trim()} title="F5 or Ctrl+Enter"><Icon name="play" /> Run</button>
    {/if}
  </div>
  <div class="dim hint">
    Scripts get <span class="mono">x2cscope</span> (this app's connection, or None) and <span class="mono">stop_requested()</span>;
    they run on the computer that runs pyX2Cscope. {app.status?.connected ? "" : "Not connected: x2cscope is None."}
  </div>
  {#if scriptUi.editorOpen}
  <div class="editor card">
    <div class="gutter mono" bind:this={gutter}>
      {#each { length: lines } as _, i (i)}<div>{i + 1}</div>{/each}
    </div>
    <textarea bind:this={editor} bind:value={source} onkeydown={keydown} spellcheck="false" class="mono code"
      onscroll={() => gutter && editor && (gutter.scrollTop = editor.scrollTop)}
      placeholder="# Python script, e.g.&#10;speed = x2cscope.get_variable('motor.speed')&#10;print(speed.get_value())"></textarea>
  </div>
  {/if}
  <div class="row">
    <h3 class="grow">Output</h3>
    {#if app.script?.exit_code !== null && app.script?.exit_code !== undefined && !running}
      <span class="badge" class:ok={app.script.exit_code === 0} class:err={app.script.exit_code !== 0}>exit code {app.script.exit_code}</span>
    {/if}
    {#if running}<span class="badge ok"><span class="dot"></span>running</span>{/if}
    <button class="small" onclick={() => (app.scriptOutput = "")}>Clear</button>
  </div>
  <pre class="output card mono" bind:this={output}>{app.scriptOutput}</pre>
</div>

<style>
  .layout {
    height: 100%;
    min-height: 520px;
    padding: 14px;
    gap: 8px;
  }

  .toolbar {
    gap: 8px;
    flex-wrap: wrap;
  }

  @media (max-width: 760px) {
    .layout {
      padding: 8px;
      height: auto;
    }

    .editor {
      flex: none;
      height: 50vh;
    }

    .output {
      flex: none;
      height: 40vh;
    }
  }

  .hint {
    font-size: 12.5px;
  }

  .editor {
    flex: 3;
    min-height: 0;
    display: flex;
    padding: 0;
    overflow: hidden;
  }

  .gutter {
    width: 48px;
    flex: none;
    padding: 10px 8px 10px 0;
    text-align: right;
    color: var(--text-dim);
    background: var(--bg-elev2);
    overflow: hidden;
    line-height: 20px;
    user-select: none;
    font-size: 12.5px;
  }

  .code {
    flex: 1;
    border: 0;
    border-radius: 0;
    resize: none;
    padding: 10px 12px;
    line-height: 20px;
    background: var(--bg);
    white-space: pre;
    overflow: auto;
    tab-size: 4;
  }

  .output {
    flex: 1;
    min-height: 100px;
    margin: 0;
    padding: 10px 12px;
    overflow: auto;
    white-space: pre-wrap;
    background: var(--bg);
  }

  .small {
    font-size: 12px;
  }
</style>
