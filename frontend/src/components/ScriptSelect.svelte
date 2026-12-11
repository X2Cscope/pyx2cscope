<script lang="ts">
  // Dropdown of the Python scripts in the folder of the current script; "Other folder…" opens a file dialog.
  import { api } from "../lib/api";
  import { basename, dirname, pickFile } from "../lib/files.svelte";
  import { app } from "../lib/state.svelte";

  let { value, onchange, disabled = false }: { value: string; onchange: (path: string) => void; disabled?: boolean } = $props();

  const OTHER = "\u0000other";
  let files = $state<string[]>([]);
  let folder = $state("");

  async function refresh() {
    try {
      const result = await api.get<{ folder: string; files: string[] }>("/api/script/folder",
        value ? { folder: dirname(value) } : {});
      folder = result.folder;
      files = result.files;
    } catch {
      files = [];
    }
  }

  // list again when the script, the variable file or the connection changes
  $effect(() => {
    void value;
    void app.status?.params.elf_file;
    refresh();
  });

  async function choose(selected: string) {
    if (selected !== OTHER) {
      onchange(selected);
      return;
    }
    const path = await pickFile("open", "script", { title: "Script", directory: folder });
    if (path) onchange(path);
    else refresh();
  }
</script>

<select class="mono" {disabled} value={value || ""} onfocus={refresh} title={value || folder}
  onchange={(e) => choose(e.currentTarget.value)}>
  {#if !value}<option value="" disabled>{files.length ? "Choose a script…" : "No script in this folder"}</option>{/if}
  {#each files as f (f)}<option value={f}>{basename(f)}</option>{/each}
  {#if value && !files.includes(value)}<option value={value}>{basename(value)}</option>{/if}
  <option value={OTHER}>Other folder…</option>
</select>

<style>
  select {
    min-width: 180px;
    max-width: 320px;
  }
</style>
