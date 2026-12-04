<script lang="ts">
  // Settings of one widget, generated from its type in registry.ts. With several selected widgets of the
  // same type, the changed fields can be applied to all of them.
  import { untrack } from "svelte";
  import Icon from "../components/Icon.svelte";
  import Modal from "../components/Modal.svelte";
  import { channelColor } from "../lib/colors";
  import { describe } from "../lib/describe.svelte";
  import { basename, dirname, pickFile } from "../lib/files.svelte";
  import { pickVariables } from "../lib/picker.svelte";
  import { app, toast } from "../lib/state.svelte";
  import type { Widget } from "../lib/types";
  import ColorField from "./ColorField.svelte";
  import { type Field, widgetType } from "./registry";

  let { widget, sameKind = 0, onsave, onclose }: {
    widget: Widget; sameKind?: number; onsave: (w: Widget, changed: string[], all: boolean) => void; onclose: () => void;
  } = $props();

  const MAX_SVG_BYTES = 4 * 1024 * 1024;
  // edited on a copy taken when the dialog opens
  const initial = untrack(() => $state.snapshot(widget)) as Widget;
  let draft = $state<Widget>(structuredClone(initial));
  let applyAll = $state(false);
  const original = JSON.stringify(initial);
  const type = $derived(widgetType(draft.kind));
  const d = $derived(draft.name && app.status?.connected ? describe(draft.name, draft.sfr) : null);
  const fields = $derived(type.fields.filter((f) => !f.when || f.when(draft)));

  function get(f: Field): any {
    const value = f.own ? (draft as any)[f.key] : draft.props[f.key];
    return value === undefined ? f.default : value;
  }

  function set(f: Field, value: any) {
    if (f.own) (draft as any)[f.key] = value;
    else draft.props[f.key] = value;
  }

  function numberValue(raw: string): number | null {
    return raw.trim() === "" || Number.isNaN(Number(raw)) ? null : Number(raw);
  }

  function placeholder(f: Field): string {
    if (f.key === "minimum" && d?.minimum !== null && d?.minimum !== undefined) return String(d.minimum);
    if (f.key === "maximum" && d?.maximum !== null && d?.maximum !== undefined) return String(d.maximum);
    return f.placeholder ?? "";
  }

  async function chooseVariable() {
    const [picked] = await pickVariables({ title: "Variable of the widget", multiple: false });
    if (picked) {
      draft.name = picked.name;
      draft.sfr = picked.sfr;
    }
  }

  async function addVars() {
    const free = (type.maxVars ?? 8) - draft.vars.length;
    if (free <= 0) return toast(`At most ${type.maxVars} variables`, "error");
    const picked = await pickVariables({ title: "Add variables", multiple: true, max: free });
    for (const p of picked) draft.vars.push({ name: p.name, sfr: p.sfr, label: "", color: "" });
  }

  function moveVar(i: number, delta: number) {
    const j = i + delta;
    if (j < 0 || j >= draft.vars.length) return;
    [draft.vars[i], draft.vars[j]] = [draft.vars[j], draft.vars[i]];
  }

  async function browseFile(f: Field) {
    const current = String(get(f) ?? "");
    const directory = dirname(current || app.script?.session_script || app.status?.params.elf_file || "");
    if (f.fileKind === "script") {
      const path = await pickFile("open", "script", { title: "Script of the button", directory });
      if (path) set(f, path);
      return;
    }
    const path = await pickFile("save", "csv", { title: "CSV file of the logger", filename: basename(current) || "log.csv", directory });
    if (path) set(f, path.toLowerCase().endsWith(".csv") ? path : `${path}.csv`);
  }

  async function loadSvg(f: Field, input: HTMLInputElement) {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    if (file.size > MAX_SVG_BYTES) return toast("The picture is larger than 4 MB", "error");
    const text = await file.text();
    if (!/<svg[\s>]/i.test(text)) return toast(`${file.name} is not an SVG file`, "error");
    set(f, text);
    draft.props.svg_name = file.name;
  }

  function toggleChannel(f: Field, name: string, on: boolean) {
    const list: string[] = Array.isArray(get(f)) ? [...get(f)] : [];
    set(f, on ? [...new Set([...list, name])] : list.filter((n) => n !== name));
  }

  function save() {
    const before = JSON.parse(original);
    const after = $state.snapshot(draft) as Widget;
    const changed = type.fields.filter((f) => JSON.stringify(f.own ? (before as any)[f.key] : before.props[f.key])
      !== JSON.stringify(f.own ? (after as any)[f.key] : after.props[f.key])).map((f) => (f.own ? f.key : `props.${f.key}`));
    if (type.binding === "many" && (type.minVars ?? 0) > after.vars.length) {
      return toast(`${type.title} needs ${type.minVars} variable${type.minVars === 1 ? "" : "s"}`, "error");
    }
    onsave(after, changed, applyAll);
  }
</script>

<Modal title="{type.title}{draft.name ? `: ${draft.name}` : ""}" {onclose} width={600}>
  {#if type.binding === "one"}
    <div class="row var">
      <span class="dim">Variable</span><span class="mono grow">{draft.name}{draft.sfr ? " (SFR)" : ""}</span>
      <button class="small" onclick={chooseVariable}><Icon name="search" size={13} /> Change…</button>
    </div>
  {:else if type.binding === "many"}
    <div class="col vars">
      <div class="row"><span class="dim grow">Variables{type.kind === "xy" ? " (first: X, second: Y)" : ""}
        {type.kind === "logger" && !draft.vars.length ? " – none: every dashboard variable is logged" : ""}</span>
        <button class="small" onclick={addVars} disabled={draft.vars.length >= (type.maxVars ?? 8)}><Icon name="plus" size={13} /> Add…</button></div>
      {#each draft.vars as v, i (v.name + v.sfr + i)}
        <div class="row varrow">
          <span class="mono grow name" title={v.name}>{type.kind === "xy" ? (i === 0 ? "X: " : "Y: ") : ""}{v.name}</span>
          <input class="lbl" bind:value={v.label} placeholder="label" />
          {#if type.kind !== "logger"}<ColorField value={v.color} fallback={channelColor(i)} onchange={(c) => (v.color = c)} />{/if}
          <button class="ghost small icon" onclick={() => moveVar(i, -1)} disabled={i === 0} title="Up"><Icon name="up" size={12} /></button>
          <button class="ghost small icon" onclick={() => moveVar(i, 1)} disabled={i === draft.vars.length - 1} title="Down"><Icon name="down" size={12} /></button>
          <button class="ghost small icon danger" onclick={() => draft.vars.splice(i, 1)} title="Remove"><Icon name="x" size={12} /></button>
        </div>
      {/each}
    </div>
  {/if}

  <div class="form">
    {#each fields as f (f.key)}
      <div class="field" class:wide={f.wide || f.kind === "textarea"}>
        <span class="lab">{f.label}</span>
        {#if f.kind === "text"}
          <input value={get(f) ?? ""} placeholder={placeholder(f)} oninput={(e) => set(f, e.currentTarget.value)} />
        {:else if f.kind === "textarea"}
          <textarea rows="3" value={get(f) ?? ""} oninput={(e) => set(f, e.currentTarget.value)}></textarea>
        {:else if f.kind === "number"}
          <input type="number" min={f.min} max={f.max} step={f.step ?? "any"} value={get(f) ?? ""} placeholder={placeholder(f)}
            oninput={(e) => set(f, numberValue(e.currentTarget.value))} />
        {:else if f.kind === "bool"}
          <label class="switch"><input type="checkbox" checked={!!get(f)} onchange={(e) => set(f, e.currentTarget.checked)} /><span></span></label>
        {:else if f.kind === "choice"}
          <select value={get(f) ?? f.options?.[0]?.[0]} onchange={(e) => set(f, e.currentTarget.value)}>
            {#each f.options ?? [] as [v, label] (v)}<option value={v}>{v === "auto" && d ? `${label}: ${d.kind}` : label}</option>{/each}
          </select>
        {:else if f.kind === "color"}
          <ColorField value={get(f) ?? ""} onchange={(c) => set(f, c)} />
        {:else if f.kind === "file"}
          <div class="row">
            <input class="grow mono" value={get(f) ?? ""} placeholder={f.fileKind === "script" ? "path of the .py file" : "path of the CSV file"}
              oninput={(e) => set(f, e.currentTarget.value)} />
            <button onclick={() => browseFile(f)}><Icon name="folder" size={14} /> Choose…</button>
          </div>
        {:else if f.kind === "svg"}
          <div class="row">
            <span class="mono grow" class:dim={!get(f)}>{get(f) ? draft.props.svg_name || "picture" : "none"}</span>
            <label class="button"><Icon name="folder" size={14} /> Choose SVG…
              <input type="file" accept=".svg,image/svg+xml" hidden onchange={(e) => loadSvg(f, e.currentTarget)} /></label>
            {#if get(f)}<button class="ghost" onclick={() => set(f, "")}>Remove</button>{/if}
          </div>
        {:else if f.kind === "channels"}
          <div class="row wrap">
            {#each app.scope?.config.channels ?? [] as c, i (c.name)}
              <label class="chip row"><input type="checkbox" checked={Array.isArray(get(f)) && get(f).includes(c.name)}
                onchange={(e) => toggleChannel(f, c.name, e.currentTarget.checked)} />
                <span class="sw" style:background={c.color || channelColor(i)}></span><span class="mono">{c.name}</span></label>
            {:else}<span class="dim">No scope channels yet (Scope view).</span>{/each}
          </div>
        {/if}
        {#if f.hint}<span class="dim hint">{f.hint}</span>{/if}
      </div>
    {/each}
  </div>
  {#if type.binding === "one" && draft.writable}
    <div class="dim note">Writes outside minimum/maximum are rejected by the backend. With a ramp rate, the value moves to the target at this rate.</div>
  {/if}

  {#snippet footer()}
    {#if sameKind > 0}
      <label class="row dim all"><input type="checkbox" bind:checked={applyAll} /> Apply the changes to the other {sameKind} selected</label>
    {/if}
    <span class="grow"></span>
    <button onclick={onclose}>Cancel</button>
    <button class="primary" onclick={save}>Save</button>
  {/snippet}
</Modal>

<style>
  .form {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px 14px;
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }

  .field.wide {
    grid-column: 1 / -1;
  }

  .lab {
    font-size: 12.5px;
    color: var(--text-dim);
  }

  .hint,
  .note {
    font-size: 12px;
  }

  .var,
  .vars {
    margin-bottom: 12px;
    gap: 6px;
  }

  .varrow {
    gap: 4px;
  }

  .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 80px;
  }

  .lbl {
    width: 110px;
  }

  .wrap {
    flex-wrap: wrap;
    gap: 6px;
  }

  .chip {
    gap: 5px;
    padding: 2px 8px;
    border: 1px solid var(--border);
    border-radius: 12px;
    font-size: 12px;
  }

  .sw {
    width: 10px;
    height: 10px;
    border-radius: 3px;
  }

  .button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 32px;
    padding: 0 12px;
    border: 1px solid var(--border);
    border-radius: 6px;
    cursor: pointer;
    background: var(--bg-elev2);
  }

  .all {
    font-size: 12.5px;
  }

  @media (max-width: 760px) {
    .form {
      grid-template-columns: 1fr;
    }
  }
</style>
