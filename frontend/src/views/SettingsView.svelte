<script lang="ts">
  // Settings: time base, theme, and access from other computers (password, external listener, QR code).
  import Icon from "../components/Icon.svelte";
  import Modal from "../components/Modal.svelte";
  import QrCode from "../components/QrCode.svelte";
  import { api, errorText } from "../lib/api";
  import { pickFile } from "../lib/files.svelte";
  import { DOCS_URL, ISSUES_URL, newIssueUrl, openExternal, RELEASES_URL, REPO_URL } from "../lib/links";
  import { app, applyTheme, theme, toast } from "../lib/state.svelte";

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
  <section class="card col">
    <h2>General</h2>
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
  </section>

  {#if tools}
    <section class="card col">
      <h2>Programmer</h2>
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
    </section>
  {/if}

  <section class="card col">
    <div class="row"><h2 class="grow">Help and feedback</h2><span class="dim">pyX2Cscope {app.info?.version ?? ""}</span></div>
    <div class="row wrap">
      <button onclick={() => openExternal(DOCS_URL)}><Icon name="file" size={14} /> Documentation</button>
      <button onclick={() => openExternal(REPO_URL)}><Icon name="code" size={14} /> pyX2Cscope on GitHub</button>
      <button onclick={() => openExternal(RELEASES_URL)}><Icon name="download" size={14} /> Releases</button>
      <button onclick={() => openExternal(ISSUES_URL)}><Icon name="search" size={14} /> Known issues</button>
      <button class="primary" onclick={() => openExternal(newIssueUrl())}><Icon name="alert" size={14} /> Report an issue</button>
    </div>
    <div class="dim small">Something missing or not working? <b>Report an issue</b> opens a new GitHub issue with the
      version and the system already filled in (you need a GitHub account).</div>
  </section>

  <section class="card col">
    <div class="row">
      <h2 class="grow">Access from other computers</h2>
      {#if external}
        <span class="badge ok"><span class="dot"></span>on</span>
      {:else}
        <span class="badge"><span class="dot"></span>off</span>
      {/if}
    </div>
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
      {/if}
    {/if}
  </section>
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

  .card {
    gap: 12px;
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
