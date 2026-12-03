<script lang="ts">
  // Built-in file browser for remote use: the server's shared folders (the desktop window uses native dialogs).
  import { api, errorText } from "../lib/api";
  import { basename, closeFileDialog, dirname, fileDialog, joinPath } from "../lib/files.svelte";
  import type { FileEntry } from "../lib/types";
  import Icon from "./Icon.svelte";
  import Modal from "./Modal.svelte";

  let folder = $state("");
  let parent = $state<string | null>(null);
  let entries = $state<FileEntry[]>([]);
  let filename = $state("");
  let error = $state("");
  let uploadInput: HTMLInputElement | undefined = $state();

  async function load(path: string) {
    try {
      const result = await api.get<{ path: string; parent: string | null; entries: FileEntry[] }>("/api/files", {
        path, kind: fileDialog.kind,
      });
      folder = result.path;
      parent = result.parent;
      entries = result.entries;
      error = "";
      localStorage.setItem("pyx2cscope-folder", folder);
    } catch (e) {
      error = errorText(e);
      if (path) load("");
    }
  }

  $effect(() => {
    if (fileDialog.open) {
      filename = fileDialog.filename;
      load(fileDialog.directory || localStorage.getItem("pyx2cscope-folder") || "");
    }
  });

  function open(entry: FileEntry) {
    if (entry.dir) load(entry.path);
    else if (fileDialog.mode === "open") closeFileDialog(entry.path);
    else filename = entry.name;
  }

  function confirm() {
    if (fileDialog.mode === "save" && filename && folder) closeFileDialog(joinPath(folder, filename));
  }

  async function upload(event: Event) {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file) return;
    try {
      const result = await api.post<{ path: string }>("/api/files/upload", file, { filename: file.name });
      closeFileDialog(result.path);
    } catch (e) {
      error = errorText(e);
    }
  }

  function size(bytes: number) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1 << 20) return `${(bytes / 1024).toFixed(1)} kB`;
    return `${(bytes / (1 << 20)).toFixed(1)} MB`;
  }

  const crumbs = $derived.by(() => {
    if (!folder) return [];
    const parts: { name: string; path: string }[] = [];
    let current = folder;
    const seen = new Set<string>();
    while (current && !seen.has(current)) {
      seen.add(current);
      parts.unshift({ name: basename(current) || current, path: current });
      let up = dirname(current);
      if (/^[A-Za-z]:$/.test(up)) up += "\\";      // "C:" is the drive root "C:\"
      if (!up || up === current) break;
      current = up;
    }
    return parts;
  });
</script>

{#if fileDialog.open}
  <Modal title={fileDialog.title} onclose={() => closeFileDialog(null)} width={720}>
    <div class="dim note">Files on the computer that runs pyX2Cscope (only the shared folders).</div>
    <div class="row crumbs">
      <button class="small" onclick={() => load("")} title="Shared folders"><Icon name="folder" size={14} /></button>
      {#each crumbs as crumb, i (i)}
        <Icon name="chevron" size={12} />
        <button class="ghost small" onclick={() => load(crumb.path)}>{crumb.name}</button>
      {/each}
    </div>
    {#if error}<div class="err">{error}</div>{/if}
    <div class="list">
      {#if parent}
        <button class="entry ghost" ondblclick={() => load(parent ?? "")} onclick={() => load(parent ?? "")}>
          <Icon name="up" size={15} /><span class="grow">..</span>
        </button>
      {/if}
      {#each entries as entry (entry.path)}
        <button class="entry ghost" onclick={() => open(entry)}>
          <Icon name={entry.dir ? "folder" : "file"} size={15} />
          <span class="grow name">{entry.name}</span>
          {#if !entry.dir}<span class="dim">{size(entry.size)}</span>{/if}
        </button>
      {/each}
      {#if !entries.length}<div class="dim pad">Empty folder</div>{/if}
    </div>
    {#if fileDialog.mode === "save"}
      <label class="field">File name <input bind:value={filename} onkeydown={(e) => e.key === "Enter" && confirm()} /></label>
    {/if}
    {#snippet footer()}
      {#if fileDialog.mode === "open"}
        <input type="file" bind:this={uploadInput} onchange={upload} hidden />
        <button onclick={() => uploadInput?.click()} title="Copy a file from this browser to the server">
          <Icon name="upload" /> Upload from this computer
        </button>
      {/if}
      <span class="grow"></span>
      <button onclick={() => closeFileDialog(null)}>Cancel</button>
      {#if fileDialog.mode === "save"}
        <button class="primary" disabled={!filename || !folder} onclick={confirm}>Save</button>
      {/if}
    {/snippet}
  </Modal>
{/if}

<style>
  .note {
    font-size: 12.5px;
  }

  .crumbs {
    flex-wrap: wrap;
    gap: 2px;
  }

  .list {
    height: 44vh;
    overflow: auto;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    padding: 4px;
  }

  .entry {
    width: 100%;
    justify-content: flex-start;
    height: 30px;
    gap: 8px;
  }

  .name {
    text-align: left;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .pad {
    padding: 10px;
  }

  .err {
    color: var(--err);
  }
</style>
