<script lang="ts" module>
  import { api, errorText } from "../lib/api";
  import { basename } from "../lib/files.svelte";
  import { app, toast } from "../lib/state.svelte";

  /** Ask, then program the target; `connect`: connect afterwards even if no connection is open. */
  export async function programTarget(connect: boolean): Promise<boolean> {
    const s = app.program?.effective;
    if (!s) return false;
    const missing = !s.hex_file ? "HEX file" : !s.device ? "device" : !s.tool ? "programmer" : "";
    if (missing) {
      toast(`Choose the ${missing} in the Program panel of the Connect view first`, "error");
      return false;
    }
    const text = `Program ${basename(s.hex_file)} into ${s.device} with ${s.tool}${s.serial ? ` (${s.serial})` : ""}?\n\n`
      + "The device is erased first; the connection is closed during programming"
      + (connect || app.status?.connected ? " and opened again afterwards." : ".");
    if (!confirm(text)) return false;
    try {
      await api.post("/api/program/start", { connect });
      return true;
    } catch (e) {
      toast(errorText(e), "error");
      return false;
    }
  }
</script>

<script lang="ts">
  // Program the firmware (HEX) into the target with the MPLAB CLI or MPLAB IPE (ipecmd).
  import Icon from "./Icon.svelte";
  import { pickFile, dirname } from "../lib/files.svelte";
  import type { ConnectedTool, ProgramSettings } from "../lib/types";

  const KNOWN_TOOLS = ["pkob4", "pkobnano", "pickit4", "pickit5", "icd4", "icd5", "ice4", "snap", "atmelice", "jlink", "edbg"];

  let open = $state(localStorage.getItem("pyx2cscope-program-open") === "1");
  let form = $state<ProgramSettings>({ hex_file: "", device: "", tool: "", serial: "", supply_power: false, supply_voltage: 0 });
  let synced = "";
  let detected = $state<ConnectedTool[] | null>(null);
  let detecting = $state(false);
  let showLog = $state(false);
  let log: HTMLPreElement | undefined = $state();

  $effect(() => localStorage.setItem("pyx2cscope-program-open", open ? "1" : "0"));

  // the session's settings from the backend (opened session, other window)
  $effect(() => {
    const s = app.program?.settings;
    if (!s) return;
    const key = JSON.stringify(s);
    if (key !== synced) {
      synced = key;
      form = { ...s };
    }
  });

  // the defaults come from the firmware project of the variable file: ask again when it changes
  let lastElf = "";
  $effect(() => {
    const elf = app.status?.params.elf_file ?? "";
    if (elf === lastElf) return;
    lastElf = elf;
    api.get("/api/program").then((info) => (app.program = info)).catch(() => {});
  });

  $effect(() => {
    void app.programOutput;
    if (showLog) requestAnimationFrame(() => log && (log.scrollTop = log.scrollHeight));
  });

  const info = $derived(app.program);
  const job = $derived(info?.state);
  const running = $derived(!!job?.running);
  const local = $derived(app.info?.local ?? true);
  const defaults = $derived(info?.defaults);
  const effective = $derived(info?.effective);
  const active = $derived(info?.tools.active ?? "");
  const backendName = $derived(active === "mplab" ? "MPLAB CLI" : active === "ipecmd" ? "MPLAB IPE (ipecmd)" : "");

  async function save() {
    try {
      synced = JSON.stringify(form);
      app.program = await api.put("/api/program/settings", $state.snapshot(form));
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function browseHex() {
    const path = await pickFile("open", "hex", { title: "Firmware image (HEX)",
      directory: dirname(form.hex_file || effective?.hex_file || app.status?.params.elf_file || "") });
    if (path) {
      form.hex_file = path;
      await save();
    }
  }

  async function detect() {
    detecting = true;
    try {
      detected = await api.get<ConnectedTool[]>("/api/program/tools");
      if (!detected.length) toast("No programmer found. Connect it with USB.", "error");
      else if (detected.length === 1 && (!form.tool || form.tool === detected[0].id)) choose(detected[0]);
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      detecting = false;
    }
  }

  function choose(tool: ConnectedTool) {
    form.tool = tool.id;
    form.serial = tool.serial;
    save();
  }

  async function cancel() {
    await api.post("/api/program/stop").catch((e) => toast(errorText(e), "error"));
  }

  async function program() {
    showLog = true;
    await programTarget(false);
  }
</script>

<section class="card col">
  <div class="row">
    <button class="ghost head grow" onclick={() => (open = !open)} aria-expanded={open}>
      <span class="chev" class:down={open}><Icon name="chevron" size={14} /></span>
      <h2>Program the target</h2>
    </button>
    {#if running}
      <span class="badge ok"><span class="dot"></span>{job?.message}</span>
    {:else if job?.ok === true}
      <span class="badge ok">{job.message}</span>
    {:else if job?.ok === false && job.finished}
      <span class="badge err">{job.message}</span>
    {/if}
    {#if !open && effective?.hex_file}
      <button class="small" onclick={program} disabled={running || !local || !info?.tools.available}
        title="Program {basename(effective.hex_file)}"><Icon name="download" size={13} /> Program</button>
    {/if}
  </div>

  {#if open}
    {#if !local}
      <div class="notice"><Icon name="lock" /> Only the computer that runs pyX2Cscope can program the target.</div>
    {/if}
    {#if info && !info.tools.available}
      <div class="notice warn"><Icon name="alert" /> No programmer tool found. Install the MPLAB CLI
        (<span class="mono">npm install -g @mplab/cli</span>) or MPLAB X (ipecmd), or set the path in Settings.</div>
    {/if}

    <label class="field">HEX file
      <div class="row">
        <input class="grow mono" bind:value={form.hex_file} onchange={save} disabled={!local || running}
          placeholder={defaults?.hex_file || "Path of the .hex file (next to the ELF file after a build)"} />
        <button onclick={browseHex} disabled={!local || running}><Icon name="folder" /> Browse</button>
      </div>
    </label>

    <div class="row wrap">
      <label class="field grow">Device
        <input class="mono" bind:value={form.device} onchange={save} disabled={!local || running}
          placeholder={defaults?.device || "e.g. dsPIC33CK256MP508"} /></label>
      <label class="field">Programmer
        <input class="mono" list="program-tools" bind:value={form.tool} onchange={save} disabled={!local || running}
          placeholder={defaults?.tool || "e.g. pkob4"} style="width:140px" />
        <datalist id="program-tools">{#each KNOWN_TOOLS as t (t)}<option value={t}></option>{/each}</datalist>
      </label>
      <label class="field">Serial number
        <input class="mono" bind:value={form.serial} onchange={save} disabled={!local || running}
          placeholder="only one connected" style="width:200px" /></label>
      <button class="detect" onclick={detect} disabled={!local || running || detecting || !info?.tools.mplab}
        title={info?.tools.mplab ? "List the connected programmers (MPLAB CLI)" : "Needs the MPLAB CLI"}>
        <Icon name="search" /> {detecting ? "Searching…" : "Detect"}</button>
    </div>

    {#if detected?.length}
      <div class="row wrap tools">
        {#each detected as t (t.serial)}
          <button class="small" class:on={form.tool === t.id && form.serial === t.serial} onclick={() => choose(t)}>
            <span class="mono">{t.id}</span> {t.name} <span class="dim mono">{t.serial}</span></button>
        {/each}
      </div>
    {/if}

    <div class="dim small">
      {#if defaults?.source}Empty fields are taken from the project <span class="mono" title={defaults.source}>{basename(defaults.source)}</span>.{/if}
      {#if backendName}Programs with the {backendName}.{/if}
      Programming erases the device; the connection is closed and opened again afterwards.
    </div>

    <div class="row">
      <label class="row dim" title="Only for boards without their own supply. Starter kits and Curiosity boards power themselves.">
        <input type="checkbox" bind:checked={form.supply_power} onchange={save} disabled={!local || running} />
        Power the target from the programmer</label>
      {#if form.supply_power}
        {#if active === "ipecmd"}
          <label class="row dim">at
            <input type="number" min="0" max="5.5" step="0.1" bind:value={form.supply_voltage} onchange={save} disabled={!local || running}
              style="width:80px" title="0: the default voltage of the device" /> V
            <span class="small">{form.supply_voltage ? "" : "(device default)"}</span></label>
        {:else}
          <span class="dim small" title="The MPLAB CLI has no voltage option; choose MPLAB IPE in Settings for another voltage">
            at the device's default voltage</span>
        {/if}
      {/if}
      <span class="grow"></span>
      <button class="ghost small" onclick={() => (showLog = !showLog)}>{showLog ? "Hide" : "Show"} output</button>
      {#if running}
        <button class="danger" onclick={cancel}><Icon name="stop" /> Cancel</button>
      {:else}
        <button class="primary" onclick={program} disabled={!local || !info?.tools.available}>
          <Icon name="download" /> {app.status?.connected ? "Program & reconnect" : "Program"}</button>
      {/if}
    </div>
    {#if showLog}<pre class="log mono" bind:this={log}>{app.programOutput || "No output yet."}</pre>{/if}
  {/if}
</section>

<style>
  .card {
    gap: 12px;
  }

  .head {
    justify-content: flex-start;
    gap: 6px;
    padding: 0;
    height: auto;
  }

  .head h2 {
    margin: 0;
  }

  .chev {
    display: inline-flex;
    transition: transform 0.15s;
  }

  .chev.down {
    transform: rotate(90deg);
  }

  .wrap {
    flex-wrap: wrap;
  }

  .detect {
    align-self: flex-end;
  }

  .tools {
    gap: 6px;
  }

  .tools .on {
    border-color: var(--accent);
  }

  .small {
    font-size: 12px;
  }

  .notice {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border-radius: 6px;
    background: var(--bg-elev2);
  }

  .warn {
    color: var(--warn);
  }

  .log {
    max-height: 260px;
    overflow: auto;
    margin: 0;
    padding: 8px 10px;
    border-radius: 6px;
    background: var(--bg);
    border: 1px solid var(--border);
    font-size: 12px;
    white-space: pre-wrap;
  }
</style>
