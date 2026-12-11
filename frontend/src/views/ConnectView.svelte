<script lang="ts">
  import Icon from "../components/Icon.svelte";
  import Modal from "../components/Modal.svelte";
  import ProgramCard, { programTarget } from "../components/ProgramCard.svelte";
  import { api, errorText } from "../lib/api";
  import { deviceInfoRows } from "../lib/deviceinfo";
  import { basename, dirname, pickFile } from "../lib/files.svelte";
  import { app, toast } from "../lib/state.svelte";
  import type { ConnectionParams, RecentSession } from "../lib/types";

  /** `onsessionconnected`: a session was opened and connected (the app then shows the Workspace). */
  let { onsessionconnected }: { onsessionconnected?: () => void } = $props();

  const BAUD_RATES = [9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600, 1000000];
  const CAN_BAUD = [125000, 250000, 500000, 1000000];
  const CAN_BUS = ["pcan_usb", "pcan_lan", "socketcan", "vector", "kvaser"];

  let params = $state<ConnectionParams>({
    elf_file: "", interface: "serial", port: "AUTO", baud_rate: 115200, host: "192.168.0.100", tcp_port: 12666,
    can_bustype: "pcan_usb", can_channel: 1, can_baud_rate: 500000, can_id_tx: 0x7f1, can_id_rx: 0x7f0,
    can_mode: "standard",
  });
  let ports = $state<{ device: string; description: string }[]>([]);
  let busy = $state(false);
  let missing = $state<{ tried: string[]; key: string }[] | null>(null);
  let missingSession = $state("");
  let synced = "";

  // take over the parameters from the backend (session opened, connected elsewhere)
  $effect(() => {
    const p = app.status?.params;
    if (!p) return;
    const key = JSON.stringify(p) + String(app.status?.connected);
    if (key === synced) return;
    synced = key;
    params = { ...p };
  });

  async function refreshPorts() {
    try {
      ports = await api.get("/api/ports");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }
  refreshPorts();

  async function browse() {
    const path = await pickFile("open", "elf", { title: "Variable file (ELF, YML or PKL)", directory: dirname(params.elf_file) });
    if (path) {
      params.elf_file = path;
      await api.put("/api/session/connection", params).catch(() => {});
    }
  }

  async function connect() {
    busy = true;
    try {
      await api.post("/api/connect", params);
      toast("Connected", "success");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  async function disconnect() {
    busy = true;
    try {
      await api.post("/api/disconnect");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  // ---------------------------------------------------------------- sessions

  async function openSession(path: string, connect = true) {
    busy = true;
    try {
      const result = await api.post("/api/session/open", { path, connect });
      if (result.missing.length) {
        missing = result.missing;
        missingSession = path;
      } else if (result.error) {
        toast(`Session loaded, connection failed: ${result.error}`, "error");
      } else {
        toast(`Session ${basename(path)} loaded`, "success");
        if (result.status?.connected) onsessionconnected?.();
      }
      if (result.project_elf) {
        toast(`${basename(path)} names no variable file: using ${basename(result.project_elf)} of the project in its folder`, "info", 6000);
      } else if (!result.own_firmware) {
        toast(`${basename(path)} names no variable file: the current one is kept`, "info", 6000);
      }
      if (result.legacy && result.legacy_path) await offerUpgrade(result.legacy_path);
      if (result.unknown?.length) {
        toast(`Not in the variable file: ${result.unknown.join(", ")}`, "error");
      }
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  /** A configuration file of an earlier version was opened: offer to rewrite it in the new format, in place. */
  async function offerUpgrade(path: string) {
    const ok = confirm(`${basename(path)} is from an earlier pyX2Cscope version.\n\n`
      + "Update it to the new format? It then also keeps the variable file, connection, dashboard, script and "
      + "program settings, and Save writes to it.\n\nEarlier pyX2Cscope versions cannot read it anymore.");
    if (!ok) return;
    try {
      const result = await api.post("/api/session/upgrade", { path });
      toast(`${basename(result.path)} is updated to the new format`, "success");
      app.session = await api.get("/api/session");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // "Program" of a recent session: open it, program its HEX file, connect (if chosen), then show the Workspace
  let switchAfterProgram = false;

  async function programSession(path: string, connect: boolean) {
    busy = true;
    try {
      const result = await api.post("/api/session/open", { path, connect: false });
      if (result.missing.length) {
        missing = result.missing;
        missingSession = path;
        return;
      }
      if (!result.own_firmware) {
        // an old configuration file without variable file, and no firmware project next to it: the programmer
        // would flash the firmware of the current connection
        toast(`${basename(path)} names no firmware and no project build was found next to it: open it, choose the `
          + "variable file, then program from the Program panel.", "error", 9000);
        return;
      }
      app.program = await api.get("/api/program");
      switchAfterProgram = await programTarget(connect);
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    const job = app.program?.state;
    if (!switchAfterProgram || !job || job.running || !job.finished) return;
    switchAfterProgram = false;
    if (job.ok && app.status?.connected) onsessionconnected?.();
    else if (!job.ok) toast(`Programming ${job.message}`, "error");
  });

  async function openSessionFile() {
    const path = await pickFile("open", "session", { title: "Open a session or a configuration file" });
    if (path) await openSession(path, false);
  }

  async function saveSession(as = false) {
    let path: string | null = app.session?.path ?? null;
    if (as || !path) {
      const name = app.status?.session_name || basename(params.elf_file).split(".")[0] || "session";
      path = await pickFile("save", "session", { title: "Save session", filename: `${name}.json`,
        directory: dirname(path || params.elf_file) });
      if (!path) return;
    }
    try {
      // Save as gives the session the name of its new file (shown in the top bar and the recent list)
      const name = as || !app.session?.path ? basename(path).replace(/\.x2cs\.json$|\.json$/i, "") : undefined;
      const result = await api.post("/api/session/save", { path, name });
      toast(`Saved ${basename(result.path)}`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function newSession() {
    // New disconnects and empties watch list, scope, dashboard and script: ask first
    const name = app.status?.session_name || "the current session";
    if (!confirm(`Start a new, empty session?\n\n${name} is closed and the target disconnected. `
      + "Changes since the last Save are only kept in the automatic backup until the next change.")) return;
    await api.post("/api/session/new").catch((e) => toast(errorText(e), "error"));
  }

  async function forget(entry: RecentSession) {
    await api.del("/api/session/recent", { path: entry.path }).catch(() => {});
    app.session = await api.get("/api/session");
  }

  async function locate() {
    const path = await pickFile("open", "elf", { title: "Locate the variable file" });
    if (!path) return;
    missing = null;
    params.elf_file = path;
    await api.put("/api/session/connection", params);
    await connect();
  }

  // ---------------------------------------------------------------- remote: a pyX2Cscope on another computer

  const REMOTE_KEY = "pyx2cscope-remote-hosts";
  const DEFAULT_REMOTE_PORT = 5000;
  const MAX_REMOTE_HOSTS = 8;
  const storedHosts: { host: string; port: number }[] = JSON.parse(localStorage.getItem(REMOTE_KEY) || "[]");
  let remoteMode = $state(false);
  let remoteHost = $state(storedHosts[0]?.host ?? "");
  let remotePort = $state(storedHosts[0]?.port ?? DEFAULT_REMOTE_PORT);
  let remoteHosts = $state(storedHosts);

  function rememberRemote(host: string, port: number) {
    remoteHosts = [{ host, port }, ...remoteHosts.filter((r) => r.host !== host || r.port !== port)].slice(0, MAX_REMOTE_HOSTS);
    localStorage.setItem(REMOTE_KEY, JSON.stringify(remoteHosts));
  }

  function forgetRemote(index: number) {
    remoteHosts = remoteHosts.filter((_, i) => i !== index);
    localStorage.setItem(REMOTE_KEY, JSON.stringify(remoteHosts));
  }

  async function openRemote(host = remoteHost.trim(), port = Number(remotePort)) {
    if (!host || !port) return toast("Enter the IP address and the port", "error");
    const pywebview = (window as any).pywebview;
    busy = true;
    try {
      if (pywebview?.api?.open_remote) {
        // desktop window: checks that it answers, then opens it in its own window
        const result = await pywebview.api.open_remote(host, port);
        if (!result?.ok) return toast(result?.error ?? "Could not open the remote pyX2Cscope", "error");
      } else {
        const base = host.includes(":") ? `http://[${host}]:${port}` : `http://${host}:${port}`;
        window.open(`${base}/`, "_blank", "noopener");
      }
      rememberRemote(host, port);
    } finally {
      busy = false;
    }
  }

  const recent = $derived(app.session?.recent ?? []);
  // one choice for every recent session: connect after opening (or after programming)
  const CONNECT_KEY = "pyx2cscope-session-connect";
  let connectOnOpen = $state(localStorage.getItem(CONNECT_KEY) !== "0");
  $effect(() => localStorage.setItem(CONNECT_KEY, connectOnOpen ? "1" : "0"));
  const canProgram = $derived(app.info?.local !== false && !!app.program?.tools.available);
  const connected = $derived(!!app.status?.connected);
  const info = $derived(app.status?.device_info ?? {});
</script>

<div class="page">
  <div class="columns">
    <section class="card col">
      <div class="row"><h2 class="grow">Connection</h2>
        {#if connected}<span class="badge ok"><span class="dot"></span>connected</span>{/if}</div>

      {#if !remoteMode}
        <label class="field">Variable file (ELF, YML or PKL)
          <div class="row">
            <input class="grow mono" bind:value={params.elf_file} placeholder="Path of the firmware ELF file" disabled={connected} />
            <button onclick={browse} disabled={connected}><Icon name="folder" /> Browse</button>
          </div>
        </label>
      {/if}

      <div class="segmented">
        <button class:on={!remoteMode && params.interface === "serial"} disabled={connected}
          onclick={() => { remoteMode = false; params.interface = "serial"; }}>Serial</button>
        <button class:on={!remoteMode && params.interface === "tcp"} disabled={connected}
          onclick={() => { remoteMode = false; params.interface = "tcp"; }}>TCP/IP</button>
        <button class:on={!remoteMode && params.interface === "can"} disabled={connected}
          onclick={() => { remoteMode = false; params.interface = "can"; }}>CAN</button>
        <button class:on={remoteMode} onclick={() => (remoteMode = true)}
          title="A pyX2Cscope running on another computer (e.g. a Raspberry Pi next to the target)">Remote</button>
      </div>

      {#if remoteMode}
        <div class="dim small">Opens a pyX2Cscope that runs on another computer, started with
          <span class="mono">pyx2cscope -w --host 0.0.0.0</span> or with <b>Allow access from other computers</b> in its
          Settings. It shows the same views and controls the target connected there; sign in with its password.</div>
        <div class="row">
          <label class="field grow">IP address or host name
            <input bind:value={remoteHost} placeholder="192.168.0.50" onkeydown={(e) => e.key === "Enter" && openRemote()} /></label>
          <label class="field">Port <input type="number" min="1" max="65535" bind:value={remotePort} style="width:110px"
            onkeydown={(e) => e.key === "Enter" && openRemote()} /></label>
        </div>
        {#if remoteHosts.length}
          <div class="col remotes">
            {#each remoteHosts as r, i (r.host + ":" + r.port)}
              <div class="row">
                <button class="ghost small mono grow left" onclick={() => { remoteHost = r.host; remotePort = r.port; }}
                  ondblclick={() => openRemote(r.host, r.port)} title="Double-click to open">{r.host}:{r.port}</button>
                <button class="small icon ghost" onclick={() => forgetRemote(i)} title="Remove from the list"><Icon name="x" size={13} /></button>
              </div>
            {/each}
          </div>
        {/if}
        <div class="row">
          <button class="primary" onclick={() => openRemote()} disabled={busy || !remoteHost.trim()}><Icon name="external" />
            {busy ? "Opening…" : "Open remote pyX2Cscope"}</button>
        </div>
      {:else if params.interface === "serial"}
        <div class="row">
          <label class="field grow">Port
            <select bind:value={params.port} disabled={connected}>
              <option value="AUTO">AUTO (first port with an LNet device)</option>
              {#each ports as p (p.device)}<option value={p.device}>{p.device} – {p.description}</option>{/each}
              {#if params.port && params.port !== "AUTO" && !ports.some((p) => p.device === params.port)}
                <option value={params.port}>{params.port}</option>
              {/if}
            </select>
          </label>
          <button class="icon refresh" onclick={refreshPorts} title="Refresh ports" disabled={connected}><Icon name="refresh" /></button>
          <label class="field">Baud rate
            <select bind:value={params.baud_rate} disabled={connected}>
              {#each BAUD_RATES as b (b)}<option value={b}>{b}</option>{/each}
            </select>
          </label>
        </div>
      {:else if params.interface === "tcp"}
        <div class="row">
          <label class="field grow">Host <input bind:value={params.host} disabled={connected} /></label>
          <label class="field">Port <input type="number" bind:value={params.tcp_port} disabled={connected} style="width:110px" /></label>
        </div>
      {:else}
        <div class="row wrap">
          <label class="field">Bus
            <select bind:value={params.can_bustype} disabled={connected}>{#each CAN_BUS as b (b)}<option>{b}</option>{/each}</select>
          </label>
          <label class="field">Channel <input bind:value={params.can_channel} disabled={connected} style="width:90px" /></label>
          <label class="field">Bit rate
            <select bind:value={params.can_baud_rate} disabled={connected}>{#each CAN_BAUD as b (b)}<option value={b}>{b / 1000}k</option>{/each}</select>
          </label>
          <label class="field">Mode
            <select bind:value={params.can_mode} disabled={connected}><option>standard</option><option>extended</option></select>
          </label>
          <label class="field">Tx ID (hex)
            <input value={params.can_id_tx.toString(16)} onchange={(e) => (params.can_id_tx = parseInt(e.currentTarget.value, 16) || 0)}
              disabled={connected} style="width:90px" /></label>
          <label class="field">Rx ID (hex)
            <input value={params.can_id_rx.toString(16)} onchange={(e) => (params.can_id_rx = parseInt(e.currentTarget.value, 16) || 0)}
              disabled={connected} style="width:90px" /></label>
        </div>
      {/if}

      <div class="row" class:hidden={remoteMode}>
        {#if connected}
          <button class="primary" onclick={disconnect} disabled={busy}><Icon name="x" /> Disconnect</button>
        {:else}
          <button class="primary" onclick={connect} disabled={busy || !params.elf_file}><Icon name="plug" />
            {busy ? "Connecting…" : "Connect"}</button>
        {/if}
      </div>
    </section>

    <section class="card col">
      <h2>Target</h2>
      {#if connected}
        <table class="kv">
          <tbody>
            {#each deviceInfoRows(info) as [label, value] (label)}<tr><td class="dim">{label}</td><td class="mono">{value}</td></tr>{/each}
            <tr><td class="dim">Variables</td><td class="mono">{app.status?.variables} (+ {app.status?.sfrs} SFRs)</td></tr>
            <tr><td class="dim">Scope streaming</td><td>{app.status?.streaming ? "supported" : "not supported by this firmware"}</td></tr>
          </tbody>
        </table>
      {:else}
        <div class="dim">Connect to see the target information.</div>
      {/if}
      <div class="dim small">Time axis of scope and stream: {app.settings.update_frequency_hz} Hz call rate of
        X2Cscope_Update() (Settings).</div>
    </section>
  </div>

  {#if !remoteMode}<ProgramCard />{/if}

  <section class="card col">
    <div class="row">
      <h2 class="grow">Sessions</h2>
      <button onclick={newSession}><Icon name="file" /> New</button>
      <button onclick={openSessionFile} title="A session, or a configuration file of an earlier pyX2Cscope version"><Icon name="folder" /> Open…</button>
      <button onclick={() => saveSession(false)}><Icon name="save" /> Save</button>
      <button onclick={() => saveSession(true)}>Save as…</button>
    </div>
    <div class="dim">A session keeps the variable file, the connection, the watch list, scope, stream, dashboard and script.
      <b>Open…</b> also reads configuration files of earlier pyX2Cscope versions (e.g. <span class="mono">pyx2cscope_config.json</span>):
      their watch and scope variables are loaded; without a variable file in it, the connection stays.</div>
    {#if recent.length}
      <label class="row connectopt" title="Open and Program connect afterwards with the connection of the session">
        <span class="switch"><input type="checkbox" bind:checked={connectOnOpen} /><span></span></span> Connect when opening
      </label>
      <table class="grid">
        <thead><tr><th>Session</th><th>Variable file</th><th>Interface</th><th>Last used</th><th></th></tr></thead>
        <tbody>
          {#each recent as entry (entry.path)}
            <tr class:gone={!entry.exists} ondblclick={() => entry.exists && !busy && openSession(entry.path, connectOnOpen)}>
              <td><div class="name">{entry.name}</div><div class="dim small mono" title={entry.path}>{entry.path}</div></td>
              <td class="mono small" title={entry.elf_file}>{basename(entry.elf_file)}</td>
              <td>{entry.interface}</td>
              <td class="dim small">{entry.used_at.replace("T", " ")}</td>
              <td>
                <!-- fixed columns: the buttons line up in every row, also when one is missing -->
                <div class="actions">
                  {#if entry.exists}
                    <button class="small" class:primary={connectOnOpen} onclick={() => openSession(entry.path, connectOnOpen)} disabled={busy}
                      title={connectOnOpen ? "Open the session and connect" : "Open the session without connecting"}>
                      <Icon name={connectOnOpen ? "play" : "folder"} size={13} /> Open</button>
                    {#if canProgram}
                      <button class="small" onclick={() => programSession(entry.path, connectOnOpen)} disabled={busy || !!app.program?.state.running}
                        title="Open the session and program its HEX file into the target{connectOnOpen ? ', then connect' : ''}">
                        <Icon name="download" size={13} /> Program</button>
                    {:else}<span></span>{/if}
                  {:else}
                    <span class="badge warn missing">file missing</span>
                  {/if}
                  <button class="small icon ghost" onclick={() => forget(entry)} title="Remove from the list"><Icon name="x" size={13} /></button>
                </div>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    {:else}
      <div class="dim">No recent sessions yet. Saved and opened sessions appear here.</div>
    {/if}
  </section>
</div>

{#if missing}
  <Modal title="Variable file not found" onclose={() => (missing = null)}>
    <div>The session <b>{basename(missingSession)}</b> was loaded, but its variable file is missing. These paths were tried:</div>
    <ul class="mono small">{#each missing[0].tried as t, i (i)}<li>{t}</li>{/each}</ul>
    <div class="dim">Locate the file (e.g. after moving the project) and pyX2Cscope connects with it; save the session to keep the new path.</div>
    {#snippet footer()}
      <button onclick={() => (missing = null)}>Close</button>
      <button class="primary" onclick={locate}><Icon name="search" /> Locate…</button>
    {/snippet}
  </Modal>
{/if}

<style>
  .page {
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    max-width: 1400px;
  }

  .columns {
    display: grid;
    grid-template-columns: minmax(420px, 1.3fr) minmax(320px, 1fr);
    gap: 16px;
  }

  .card {
    gap: 12px;
  }

  .wrap {
    flex-wrap: wrap;
  }

  .refresh {
    align-self: flex-end;
  }

  .hidden {
    display: none;
  }

  .remotes {
    gap: 2px;
  }

  .left {
    justify-content: flex-start;
  }

  .kv td {
    padding: 2px 12px 2px 0;
  }

  .small {
    font-size: 12px;
  }

  .name {
    font-weight: 500;
  }

  .actions {
    display: grid;
    grid-template-columns: 84px 96px 28px;
    gap: 6px;
    justify-content: end;
    align-items: center;
  }

  .actions .missing {
    grid-column: 1 / span 2;
    justify-self: end;
  }

  .connectopt {
    gap: 8px;
    align-self: flex-start;
    font-size: 13px;
  }

  tr.gone td {
    opacity: 0.6;
  }

  @media (max-width: 1000px) {
    .columns {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 760px) {
    .page {
      padding: 8px;
      gap: 10px;
    }

    .columns {
      grid-template-columns: minmax(0, 1fr);
    }

    .row {
      flex-wrap: wrap;
    }

    table.grid thead {
      display: none;
    }

    table.grid tr {
      display: block;
      padding: 6px 0;
      border-bottom: 1px solid var(--border);
    }

    table.grid td {
      display: block;
      border: 0;
      padding: 2px 4px;
    }

    .actions {
      justify-content: start;
    }
  }
</style>
