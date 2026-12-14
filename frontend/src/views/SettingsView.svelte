<script lang="ts">
  // Settings: time base, theme, and access from other computers (password, external listener, QR code).
  import Icon from "../components/Icon.svelte";
  import Modal from "../components/Modal.svelte";
  import SettingsSection from "../components/SettingsSection.svelte";
  import QrCode from "../components/QrCode.svelte";
  import { api, errorText } from "../lib/api";
  import { pickFile, pickFolder } from "../lib/files.svelte";
  import { startTour } from "../lib/tour.svelte";
  import { installUpdate, restartApp, updateSettings } from "../components/UpdateDialog.svelte";

  async function checkNow() {
    try {
      app.update = await api.post("/api/update/check");
      if (!app.update?.newer) toast("pyX2Cscope is up to date", "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }
  import { NAVIGATION_TOUR } from "../lib/tours";
  import { DOCS_URL, ISSUES_URL, newIssueUrl, openExternal, RELEASES_URL, REPO_URL } from "../lib/links";
  import { app, applyTheme, theme, toast } from "../lib/state.svelte";
  import type { RemoteClient } from "../lib/types";

  let frequency = $state(20000);
  let port = $state(5000);
  let password = $state("");
  let repeat = $state("");
  let busy = $state(false);
  let qrUrl = $state<string | null>(null);
  let currentTheme = $state(theme());
  // the top bar can switch the theme too
  $effect(() => {
    const observer = new MutationObserver(() => (currentTheme = theme()));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => observer.disconnect();
  });

  $effect(() => {
    frequency = app.settings.update_frequency_hz;
  });
  $effect(() => {
    if (app.remote) port = app.remote.port;
  });

  const remote = $derived(app.remote);
  const local = $derived(app.info?.local ?? true);
  const external = $derived(!!remote && (remote.running || remote.main_is_external));
  // phones often cannot resolve host names: offer IP addresses first
  const urls = $derived([...(remote?.urls ?? [])].sort((a, b) => Number(/\/\/\d/.test(b)) - Number(/\/\/\d/.test(a))));

  async function saveFrequency() {
    try {
      await api.put("/api/settings", { update_frequency_hz: Number(frequency) });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function update(changes: { enabled?: boolean; port?: number }) {
    busy = true;
    try {
      app.remote = await api.put("/api/remote", changes);
      if (app.remote?.error) toast(app.remote.error, "error");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  async function savePassword() {
    if (password !== repeat) return toast("The two passwords differ", "error");
    busy = true;
    try {
      app.remote = await api.put("/api/remote/password", { password });
      password = repeat = "";
      toast("Password saved. Devices signed in before must sign in again.", "success");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  async function removePassword() {
    if (!confirm("Remove the password? Other computers are refused afterwards.")) return;
    try {
      app.remote = await api.del("/api/remote/password");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // ---------------------------------------------------------------- sign-in of other computers

  const SESSION_CHOICES: [number, string][] = [
    [1, "1 hour"], [4, "4 hours"], [8, "8 hours (a working day)"], [12, "12 hours"], [24, "1 day"], [168, "1 week"], [720, "30 days"],
  ];

  /** The choices, with the stored value added if it is not one of them. */
  function sessionChoices(current: number): [number, string][] {
    return SESSION_CHOICES.some(([h]) => h === current) ? SESSION_CHOICES : [[current, `${current} hours`], ...SESSION_CHOICES];
  }

  async function setSessionHours(hours: number) {
    try {
      app.remote = await api.put("/api/remote/session", { hours });
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  // folders other computers may use (the folders of Settings can be changed on this computer only)
  type SharedFolder = { path: string; source: "start" | "settings" | "in use" };
  let shared = $state<SharedFolder[]>([]);
  let newFolder = $state("");
  const savedFolders = $derived(shared.filter((f) => f.source === "settings").map((f) => f.path));

  async function loadShared() {
    try {
      shared = (await api.get<{ folders: SharedFolder[] }>("/api/files/shared")).folders;
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function saveShared(folders: string[]) {
    busy = true;
    try {
      shared = (await api.put<{ folders: SharedFolder[] }>("/api/files/shared", { folders })).folders;
      return true;
    } catch (e) {
      toast(errorText(e), "error");
      return false;
    } finally {
      busy = false;
    }
  }

  async function addFolder() {
    const path = newFolder.trim();
    if (path && (await saveShared([...savedFolders, path]))) newFolder = "";
  }

  async function browseFolder() {
    const path = await pickFolder();
    if (path) await saveShared([...savedFolders, path]);
  }

  $effect(() => {
    if (remote) loadShared();
  });

  async function signOutAll() {
    if (!confirm("Sign out every device of other computers? They need the password again; the password stays.")) return;
    busy = true;
    try {
      app.remote = await api.post("/api/remote/signout");
      toast("All devices were signed out", "success");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  async function signOutDevice(c: RemoteClient) {
    const who = c.name ? `${c.name} (${c.address})` : c.address;
    if (!confirm(`Sign out ${who}? The device needs the password again; the other devices stay signed in.`)) return;
    busy = true;
    try {
      app.remote = await api.post("/api/remote/signout", { id: c.id });
      toast(`${who} was signed out`, "success");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      busy = false;
    }
  }

  function clock(seconds: number): string {
    const d = new Date(seconds * 1000);
    const sameDay = d.toDateString() === new Date().toDateString();
    return sameDay ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
      : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  }

  /** "Chrome on Android" from a user agent. */
  function deviceName(agent: string): string {
    const browser = /Edg\//.test(agent) ? "Edge" : /Chrome\//.test(agent) ? "Chrome" : /Firefox\//.test(agent) ? "Firefox"
      : /Safari\//.test(agent) ? "Safari" : /python|httpx|curl/i.test(agent) ? "program" : "browser";
    const system = /Android/.test(agent) ? "Android" : /iPhone|iPad/.test(agent) ? "iOS" : /Windows/.test(agent) ? "Windows"
      : /Mac OS/.test(agent) ? "macOS" : /Linux/.test(agent) ? "Linux" : "";
    return system ? `${browser} on ${system}` : browser;
  }

  // ---------------------------------------------------------------- programmer tool (Program panel of the Connect view)

  const tools = $derived(app.program?.tools);

  async function setProgrammer(changes: { backend?: string; mplab?: string; ipecmd?: string }) {
    try {
      await api.put("/api/program/paths", changes);
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function browseTool(key: "mplab" | "ipecmd") {
    const path = await pickFile("open", "program", { title: key === "mplab" ? "MPLAB CLI (mplab.cmd)" : "MPLAB IPE command line (ipecmd)" });
    if (path) await setProgrammer({ [key]: path });
  }

  function setTheme(value: "dark" | "light") {
    currentTheme = value;
    applyTheme(value);
  }
</script>

<div class="page">
  <SettingsSection id="general" title="General">
    <label class="field">X2Cscope_Update() call rate on the target (Hz) – time axis of scope and stream
      <div class="row">
        <input type="number" min="1" bind:value={frequency} onchange={saveFrequency} style="width:150px" />
        <span class="dim">e.g. the frequency of the control interrupt</span>
      </div>
    </label>
    <div class="field">Theme
      <div class="segmented">
        <button class:on={currentTheme === "dark"} onclick={() => setTheme("dark")}><Icon name="moon" size={14} /> Dark</button>
        <button class:on={currentTheme === "light"} onclick={() => setTheme("light")}><Icon name="sun" size={14} /> Light</button>
      </div>
    </div>
  </SettingsSection>

  {#if tools}
    <SettingsSection id="programmer" title="Programmer">
      <div class="dim">Tool that programs the HEX file into the target (Program panel of the Connect view).</div>
      <div class="field">Use
        <div class="segmented">
          {#each [["auto", "Automatic"], ["mplab", "MPLAB CLI"], ["ipecmd", "MPLAB IPE"]] as [id, label] (id)}
            <button class:on={tools.backend === id} disabled={!local} onclick={() => setProgrammer({ backend: id })}>{label}</button>
          {/each}
        </div>
      </div>
      {#each [["mplab", "MPLAB CLI", tools.mplab, tools.mplab_configured], ["ipecmd", "MPLAB IPE (ipecmd)", tools.ipecmd, tools.ipecmd_configured]] as [key, label, found, configured] (key)}
        <div class="row wrap">
          <span class="toolname">{label}</span>
          {#if found}<span class="mono grow small" title={found}>{found}</span>{:else}<span class="warn grow small">not found</span>{/if}
          {#if configured}
            <button class="small" disabled={!local} onclick={() => setProgrammer({ [key]: "" })} title="Find it automatically again">Automatic</button>
          {/if}
          <button class="small" disabled={!local} onclick={() => browseTool(key as "mplab" | "ipecmd")}><Icon name="folder" size={13} /> Choose…</button>
        </div>
      {/each}
      <div class="dim small">Automatic uses the MPLAB CLI (<span class="mono">npm install -g @mplab/cli</span>), else ipecmd of
        the newest MPLAB X. Only the MPLAB CLI can list the connected programmers.</div>
    </SettingsSection>
  {/if}

  {#if app.update}
    {@const u = app.update}
    <SettingsSection id="updates" title="Updates">
      {#snippet extra()}<span class="dim">installed {u.current}{u.latest ? ` · newest ${u.latest}` : ""}</span>{/snippet}
      {#if u.kind === "dev"}
        <div class="dim small">This pyX2Cscope runs from a source checkout: it only reports new versions; update it with
          <span class="mono">git pull</span>.</div>
      {/if}
      <div class="row wrap">
        <label class="field">Look for a newer version
          <select value={u.interval} disabled={!local} onchange={(e) => updateSettings({ interval: e.currentTarget.value })}>
            <option value="start">at every start</option><option value="week">once a week</option>
            <option value="month">once a month</option><option value="never">never</option>
          </select></label>
        {#if u.kind !== "dev"}
          <label class="row auto" title="Found at start: installed in the background ({u.kind === 'exe' ? 'when pyX2Cscope closes' : 'with pip'})">
            <span class="switch"><input type="checkbox" checked={u.auto_install} disabled={!local}
              onchange={(e) => updateSettings({ auto_install: e.currentTarget.checked })} /><span></span></span>
            Install updates automatically</label>
        {/if}
        <span class="grow"></span>
        <button onclick={checkNow} disabled={!local || u.state === "checking" || u.state === "installing"}>
          <Icon name="refresh" size={14} /> {u.state === "checking" ? "Checking…" : "Check now"}</button>
        {#if u.newer && u.installable && u.state !== "installed"}
          <button class="primary" onclick={installUpdate} disabled={!local || u.state === "installing"}>
            <Icon name="download" size={14} /> {u.state === "installing" ? "Installing…" : `Install ${u.latest}`}</button>
        {/if}
        {#if u.restart_needed && u.can_restart}
          <button class="primary" onclick={restartApp}><Icon name="refresh" size={14} /> Restart now</button>
        {/if}
      </div>
      <div class="dim small">
        {#if u.message}{u.message}
        {:else if u.newer}pyX2Cscope {u.latest} is available{u.offer ? "" : " (skipped)"}.
        {:else if u.last_check}Up to date (checked {new Date(u.last_check * 1000).toLocaleString()}).
        {:else}Not checked yet.{/if}
        {#if u.kind === "pip"}Installs with pip into the Python that runs pyX2Cscope.{:else if u.kind === "exe"}The executable is updated when pyX2Cscope closes.{/if}
      </div>
    </SettingsSection>
  {/if}

  <SettingsSection id="help" title="Help and feedback">
    {#snippet extra()}<span class="dim">pyX2Cscope {app.info?.version ?? ""}</span>{/snippet}
    <div class="row wrap">
      <button onclick={() => openExternal(DOCS_URL)}><Icon name="file" size={14} /> Documentation</button>
      <button onclick={() => openExternal(REPO_URL)}><Icon name="code" size={14} /> pyX2Cscope on GitHub</button>
      <button onclick={() => openExternal(RELEASES_URL)}><Icon name="download" size={14} /> Releases</button>
      <button onclick={() => openExternal(ISSUES_URL)}><Icon name="search" size={14} /> Known issues</button>
      <button onclick={() => startTour("navigation", NAVIGATION_TOUR)}><Icon name="info" size={14} /> Tour of the app</button>
      <button class="primary" onclick={() => openExternal(newIssueUrl())}><Icon name="alert" size={14} /> Report an issue</button>
    </div>
    <div class="dim small">Something missing or not working? <b>Report an issue</b> opens a new GitHub issue with the
      version and the system already filled in (you need a GitHub account).</div>
  </SettingsSection>

  <SettingsSection id="remote" title="Access from other computers">
    {#snippet extra()}
      {#if external}
        <span class="badge ok"><span class="dot"></span>on</span>
      {:else}
        <span class="badge"><span class="dot"></span>off</span>
      {/if}
    {/snippet}
    <div class="dim">Phones, tablets and other computers in your network can open pyX2Cscope and sign in with a password.
      Anyone with the password can write target variables and run Python scripts on this computer.</div>

    {#if !local}
      <div class="notice"><Icon name="lock" /> You are signed in from another computer. Only the computer that runs
        pyX2Cscope can change these settings. <a href="/logout">Sign out</a></div>
    {/if}

    {#if remote}
      {#if remote.main_is_external}
        <div class="dim">pyX2Cscope was started with <span class="mono">--host 0.0.0.0</span>: it accepts other computers on
          port {remote.port} as long as a password is set.</div>
      {:else}
        <div class="row">
          <label class="row"><span class="switch"><input type="checkbox" checked={remote.enabled} disabled={!local || busy || !remote.password_set}
            onchange={(e) => update({ enabled: e.currentTarget.checked })} /><span></span></span> Allow access from other computers</label>
          <label class="row dim">port <input type="number" min="1" max="65535" bind:value={port} disabled={!local || busy} style="width:100px"
            onchange={() => update({ port: Number(port) })} /></label>
        </div>
        {#if !remote.password_set}<div class="warn">Set a password first.</div>{/if}
        {#if remote.error}<div class="err">{remote.error}</div>{/if}
      {/if}

      {#if external && urls.length}
        <div class="col urls">
          <h3>Addresses for other devices</h3>
          {#each urls as url (url)}
            <div class="row"><span class="mono grow">{url}</span>
              <button class="small" onclick={() => (qrUrl = url)}><Icon name="grid" size={13} /> QR code</button></div>
          {/each}
          {#if !remote.password_set}<div class="warn">No password set: they are refused until you set one.</div>{/if}
        </div>
      {/if}

      {#if local}
        <h3>Password</h3>
        <div class="row wrap">
          <input type="password" bind:value={password} placeholder={remote.password_set ? "New password" : "Password"} autocomplete="new-password" />
          <input type="password" bind:value={repeat} placeholder="Repeat" autocomplete="new-password"
            onkeydown={(e) => e.key === "Enter" && savePassword()} />
          <button class="primary" disabled={busy || password.length < 6} onclick={savePassword}>
            {remote.password_set ? "Change password" : "Set password"}</button>
          {#if remote.password_set}<button class="danger" onclick={removePassword}>Remove</button>{/if}
        </div>
        <div class="dim small">{remote.password_set ? "A password is set. Changing it signs out every device." : "At least 6 characters."}
          The password is stored as a hash in the pyX2Cscope configuration folder of this computer.</div>

        <h3>Sign-in</h3>
        <div class="row wrap">
          <label class="row">Signed-in devices stay signed in for
            <select value={String(remote.session_hours)} disabled={busy} onchange={(e) => setSessionHours(Number(e.currentTarget.value))}>
              {#each sessionChoices(remote.session_hours) as [hours, label] (hours)}<option value={String(hours)}>{label}</option>{/each}
            </select></label>
        </div>
        <div class="dim small">Afterwards the device asks for the password again, and its live connection is closed. Applies to new
          sign-ins.</div>

        <h3>Shared folders</h3>
        <div class="dim small">Other computers see only these folders in the file browser (not the home folder). The
          folders of the files in use (ELF file, session, dashboard, script) are added by themselves.</div>
        <table class="clients">
          <tbody>
            {#each shared as f (f.path)}
              <tr>
                <td class="mono">{f.path}</td>
                <td class="dim">{f.source === "start" ? "start folder / --root" : f.source === "settings" ? "added here" : "file in use"}</td>
                <td>{#if f.source === "settings" && local}<button class="small" disabled={busy}
                  onclick={() => saveShared(savedFolders.filter((p) => p !== f.path))} title="Stop sharing this folder">Remove</button>{/if}</td>
              </tr>
            {/each}
          </tbody>
        </table>
        {#if local}
          <div class="row wrap">
            <input class="grow" bind:value={newFolder} placeholder="Folder to share, e.g. C:\work\bench"
              onkeydown={(e) => e.key === "Enter" && addFolder()} />
            <button disabled={busy || !newFolder.trim()} onclick={addFolder}>Add</button>
            {#if app.info?.desktop}<button disabled={busy} onclick={browseFolder}>Browse…</button>{/if}
          </div>
        {/if}

        <div class="row"><h3 class="grow">Signed-in devices</h3>
          {#if remote.clients.length}<button class="danger small" disabled={busy} onclick={signOutAll}>Sign out all devices</button>{/if}</div>
        {#if remote.clients.length}
          <table class="clients">
            <thead><tr><th>Name</th><th>Address</th><th>Device</th><th>Signed in</th><th>Expires</th><th></th><th></th></tr></thead>
            <tbody>
              {#each remote.clients as c (c.id)}
                <tr>
                  <td>{#if c.name}{c.name}{:else}<span class="dim">no name</span>{/if}</td>
                  <td class="mono">{c.address}</td>
                  <td class="dim small" title={c.agent}>{deviceName(c.agent)}</td>
                  <td class="small">{clock(c.since)}</td>
                  <td class="small">{clock(c.expires)}</td>
                  <td>{#if c.connected}<span class="badge ok"><span class="dot"></span>live</span>{:else}<span class="badge">idle</span>{/if}</td>
                  <td>{#if local}<button class="small" disabled={busy} onclick={() => signOutDevice(c)}
                    title="Sign out only this device">Sign out</button>{/if}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        {:else}
          <div class="dim small">No device of another computer is signed in at the moment.</div>
        {/if}
      {/if}
    {/if}
  </SettingsSection>
</div>

{#if qrUrl}
  <Modal title="Open pyX2Cscope on a phone" onclose={() => (qrUrl = null)} width={420}>
    <div class="qr col">
      <QrCode text={qrUrl} />
      <div class="mono">{qrUrl}</div>
      <div class="dim small">Scan with the phone camera. The phone must be in the same network; it asks for the password.</div>
      {#if urls.length > 1}
        <select bind:value={qrUrl}>{#each urls as url (url)}<option value={url}>{url}</option>{/each}</select>
      {/if}
    </div>
  </Modal>
{/if}

<style>
  .page {
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    max-width: 900px;
  }

  .wrap {
    flex-wrap: wrap;
  }

  .small {
    font-size: 12.5px;
  }

  .urls {
    gap: 6px;
  }

  .clients {
    border-collapse: collapse;
    width: 100%;
  }

  .clients th,
  .clients td {
    text-align: left;
    padding: 4px 8px;
    border-bottom: 1px solid var(--border);
  }

  .clients th {
    font-weight: 500;
    font-size: 12px;
    color: var(--text-dim);
  }

  .auto {
    gap: 8px;
    align-self: flex-end;
    height: 32px;
  }

  .toolname {
    width: 150px;
    flex: none;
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

  .err {
    color: var(--err);
  }

  @media (max-width: 760px) {
    .page {
      padding: 8px;
    }

    .row {
      flex-wrap: wrap;
    }
  }

  .qr {
    align-items: center;
    text-align: center;
    gap: 10px;
  }
</style>
