<script lang="ts">
  import { onMount } from "svelte";
  import CommandPalette, { type Command } from "./components/CommandPalette.svelte";
  import FileBrowser from "./components/FileBrowser.svelte";
  import Icon from "./components/Icon.svelte";
  import Toasts from "./components/Toasts.svelte";
  import Tour from "./components/Tour.svelte";
  import UpdateDialog from "./components/UpdateDialog.svelte";
  import { startTour, tourSeen } from "./lib/tour.svelte";
  import { NAVIGATION_TOUR } from "./lib/tours";
  import VariablePicker from "./components/VariablePicker.svelte";
  import { api, errorText } from "./lib/api";
  import { basename, dirname, pickFile } from "./lib/files.svelte";
  import { DOCS_URL, newIssueUrl, openExternal, REPO_URL } from "./lib/links";
  import { app, applyTheme, startApp, theme, toast } from "./lib/state.svelte";
  import ConnectView from "./views/ConnectView.svelte";
  import ScopeView from "./views/ScopeView.svelte";
  import ScriptView from "./views/ScriptView.svelte";
  import SettingsView from "./views/SettingsView.svelte";
  import WatchView from "./views/WatchView.svelte";
  import WorkspaceView from "./views/WorkspaceView.svelte";

  type ViewName = "connect" | "workbench" | "watch" | "scope" | "script" | "settings";
  const views: { id: ViewName; label: string; icon: string; key: string }[] = [
    { id: "connect", label: "Connect", icon: "plug", key: "1" },
    { id: "workbench", label: "Workspace", icon: "grid", key: "2" },
    { id: "watch", label: "Watch", icon: "eye", key: "3" },
    { id: "scope", label: "Scope", icon: "scope", key: "4" },
    { id: "script", label: "Script", icon: "code", key: "5" },
  ];
  // every start opens the Connect view (the last view is not restored)
  let view = $state<ViewName>("connect");
  let reloading = $state(false);

  const FIRST_TOUR_DELAY_MS = 600;     // let the views render first

  onMount(() => {
    startApp().catch((e) => toast(errorText(e), "error"));
    // shown once, at the first start; afterwards from Ctrl+K or Settings
    if (!tourSeen("navigation")) setTimeout(() => startTour("navigation", NAVIGATION_TOUR), FIRST_TOUR_DELAY_MS);
  });

  function keydown(event: KeyboardEvent) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      paletteOpen = !paletteOpen;
    } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && view !== "script") {
      event.preventDefault();          // the Script view saves the script with Ctrl+S
      saveSession();
    } else if (event.altKey && /^[1-5]$/.test(event.key)) {
      event.preventDefault();
      view = views[Number(event.key) - 1].id;
    }
  }

  let paletteOpen = $state(false);
  let currentTheme = $state(theme());

  function toggleTheme() {
    currentTheme = currentTheme === "dark" ? "light" : "dark";
    applyTheme(currentTheme);
  }

  async function call(path: string, body: unknown = {}, done = "") {
    try {
      await api.post(path, body);
      if (done) toast(done, "success");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  async function openSession() {
    const path = await pickFile("open", "session", { title: "Open a session or a configuration file" });
    if (path) await call("/api/session/open", { path, connect: false }, `Opened ${basename(path)}`);
  }

  async function saveSession() {
    let path = app.session?.path ?? null;
    if (!path) {
      path = await pickFile("save", "session", { title: "Save session", filename: "session.json",
        directory: dirname(app.status?.params.elf_file ?? "") });
      if (!path) return;
    }
    await call("/api/session/save", { path, name: app.session?.path ? undefined : basename(path).replace(/\.json$/i, "") },
      "Session saved");
  }

  async function revertSession() {
    const name = app.status?.session_name || "the session";
    if (!confirm(`Revert ${name}?\n\nThe changes since it was opened or saved are discarded and it is loaded from its file again.`)) return;
    await call("/api/session/revert", {}, `${name} loaded from its file again`);
  }

  const commands = $derived.by<Command[]>(() => {
    const connected = !!app.status?.connected;
    const scopeRunning = !!app.scope && app.scope.state !== "idle";
    const scriptPath = (app.script?.running ? app.script.path : app.script?.session_script) || "";
    return [
      ...views.map((v) => ({ id: `view:${v.id}`, title: `Go to ${v.label}`, group: "View" as const, icon: v.icon,
        keywords: `${v.id} view open show alt+${v.key}`, run: () => (view = v.id) })),
      { id: "view:settings", title: "Go to Settings", group: "View", icon: "gear", keywords: "settings password remote qr call rate",
        run: () => (view = "settings") },
      { id: "theme", title: currentTheme === "dark" ? "Switch to light mode" : "Switch to dark mode", group: "Action",
        icon: currentTheme === "dark" ? "sun" : "moon", keywords: "theme dark light mode colour color", run: toggleTheme },
      { id: "connect", title: "Connect", group: "Action", icon: "plug", keywords: "connect target", enabled: !connected
        && !!app.status?.params.elf_file, run: () => call("/api/connect", app.status?.params, "Connected") },
      { id: "disconnect", title: "Disconnect", group: "Action", icon: "x", keywords: "disconnect close", enabled: connected,
        run: () => call("/api/disconnect") },
      { id: "reload", title: "Reload the variable file", group: "Action", icon: "refresh", keywords: "reload elf rebuild",
        enabled: connected, run: reload },
      { id: "single", title: "Scope: single capture", group: "Action", icon: "single", keywords: "scope capture single shot",
        enabled: connected && !scopeRunning && !!app.scope?.config.channels.length,
        run: () => call("/api/scope/start", { single: true }) },
      { id: "scope-run", title: scopeRunning ? "Scope: stop" : "Scope: run continuously", group: "Action",
        icon: scopeRunning ? "stop" : "play", keywords: "scope capture run stop continuous",
        enabled: connected && !!app.scope?.config.channels.length,
        run: () => call(scopeRunning ? "/api/scope/stop" : "/api/scope/start", { single: false }) },
      { id: "script", title: app.script?.running ? "Stop the script" : `Run the script ${scriptPath ? basename(scriptPath) : ""}`,
        group: "Action", icon: app.script?.running ? "stop" : "play", keywords: "script run stop python",
        enabled: !!app.script?.running || !!scriptPath,
        run: () => call(app.script?.running ? "/api/script/stop" : "/api/script/run", { path: scriptPath }) },
      { id: "session-open", title: "Open a session or configuration file…", group: "Action", icon: "folder",
        keywords: "open session load config json", run: openSession },
      { id: "session-save", title: "Save the session", group: "Action", icon: "save", keywords: "save session", run: saveSession },
      { id: "dashboard", title: "Open the dashboard", group: "Action", icon: "external", keywords: "dashboard window",
        run: openDashboard },
      { id: "tour-navigation", title: "Tour: the views and the top bar", group: "Help", icon: "info",
        keywords: "tour guide introduction help walkthrough navigation start", run: () => startTour("navigation", NAVIGATION_TOUR) },
      { id: "docs", title: "API documentation (/docs)", group: "Help", icon: "external", keywords: "api rest openapi docs",
        run: () => window.open("/docs", "_blank") },
      { id: "help-docs", title: "pyX2Cscope documentation", group: "Help", icon: "file", keywords: "help manual docs documentation",
        run: () => openExternal(DOCS_URL) },
      { id: "help-repo", title: "pyX2Cscope on GitHub", group: "Help", icon: "code", keywords: "github source repository",
        run: () => openExternal(REPO_URL) },
      { id: "help-issue", title: "Report an issue / request a feature", group: "Help", icon: "alert",
        keywords: "bug issue problem feature missing feedback github", run: () => openExternal(newIssueUrl()) },
    ];
  });

  async function reload() {
    reloading = true;
    try {
      await api.post("/api/reload");
      toast("Variables reloaded from the rebuilt file", "success");
    } catch (e) {
      toast(errorText(e), "error");
    } finally {
      reloading = false;
    }
  }

  function openDashboard() {
    const pywebview = (window as any).pywebview;
    if (pywebview?.api?.open_dashboard) pywebview.api.open_dashboard();
    else window.open("/dashboard", "pyx2cscope-dashboard");
  }

  const status = $derived(app.status);
  const remoteClients = $derived(app.remote?.clients ?? []);
  const deviceText = $derived.by(() => {
    if (!status?.connected) return "Not connected";
    const p = status.params;
    const where = p.interface === "serial" ? p.port : p.interface === "tcp" ? `${p.host}:${p.tcp_port}` : `CAN ${p.can_channel}`;
    return `${basename(p.elf_file)} · ${where}`;
  });

  // elf_changed is only sent with status events; ask again now and then while connected
  onMount(() => {
    const timer = setInterval(async () => {
      if (!app.status?.connected || app.status.elf_changed) return;
      try {
        const s = await api.get("/api/status");
        if (s.elf_changed) app.status = s;
      } catch {
        /* backend gone: the socket shows it */
      }
    }, 3000);
    return () => clearInterval(timer);
  });
</script>

<svelte:window onkeydown={keydown} />

<div class="shell">
  <aside class="nav">
    <div class="logo" data-tour="nav-logo" title="pyX2Cscope {app.info?.version ?? ''}">
      <img src="/logo.png" width="36" height="36" alt="pyX2Cscope" />
    </div>
    {#each views as v (v.id)}
      <button class="navbtn" data-tour="nav-{v.id}" class:on={view === v.id} onclick={() => (view = v.id)} title="{v.label} (Alt+{v.key})">
        <Icon name={v.icon} size={20} />
        <span>{v.label}</span>
      </button>
    {/each}
    <span class="grow"></span>
    <button class="navbtn" data-tour="nav-dashboard" onclick={openDashboard} title="Open the dashboard (own window)">
      <Icon name="external" size={20} /><span>Dashboard</span>
    </button>
    <button class="navbtn" data-tour="nav-settings" class:on={view === "settings"} onclick={() => (view = "settings")} title="Settings, access from other computers">
      <Icon name="gear" size={20} /><span>Settings</span>
    </button>
  </aside>

  <main>
    <header class="topbar">
      <div class="title" data-tour="top-session">
        <!-- the session name (file in the tooltip), a dot while it differs from its file, Save and Revert -->
        <span class="session" title={status?.session_path || "not saved yet"}>{status?.session_name || "Untitled session"}</span>
        {#if status?.session_modified}<span class="modified" title="Changed since it was opened or saved">●</span>{/if}
        <button class="ghost icon sessionbtn" onclick={saveSession} disabled={!!status?.session_path && !status?.session_modified}
          title={status?.session_path ? "Save the session (Ctrl+S)" : "Save the session to a file"}><Icon name="save" size={19} /></button>
        {#if status?.session_path}
          <button class="ghost icon sessionbtn" onclick={revertSession} disabled={!status?.session_modified}
            title="Revert: load the session from its file again (discards the changes)"><Icon name="undo" size={19} /></button>
        {/if}
      </div>
      <span class="grow"></span>
      {#if status?.elf_changed}
        <div class="banner">
          <Icon name="alert" /> The variable file was rebuilt.
          <button class="small primary" disabled={reloading} onclick={reload}><Icon name="refresh" size={14} /> Reload</button>
        </div>
      {/if}
      {#if !app.socketOpen}
        <span class="badge err"><span class="dot"></span>Backend not reachable</span>
      {/if}
      <button class="badge {status?.connected ? 'ok' : ''} statusbtn" data-tour="top-status" onclick={() => (view = "connect")} title="Connection">
        <span class="dot"></span>{deviceText}
      </button>
      {#if remoteClients.length && app.info?.local !== false}
        <!-- only on this computer, only while devices of other computers are signed in -->
        <button class="badge warn statusbtn" onclick={() => (view = "settings")}
          title="Signed in from other computers: {remoteClients.map((c) => (c.name ? `${c.name} (${c.address})` : c.address)).join(', ')}. Manage them in Settings.">
          <Icon name="eye" size={13} /> {remoteClients.length} remote {remoteClients.length === 1 ? "device" : "devices"}
        </button>
      {/if}
      {#if status?.connected && status.streaming}<span class="badge" title="The firmware supports scope streaming">streaming ready</span>{/if}
      <button class="ghost small icon" data-tour="top-theme" onclick={toggleTheme} title={currentTheme === "dark" ? "Light mode" : "Dark mode"}>
        <Icon name={currentTheme === "dark" ? "sun" : "moon"} size={15} /></button>
      <button class="ghost small" data-tour="top-help" onclick={() => (paletteOpen = true)} title="Actions and help (Ctrl+K)">
        <Icon name="search" size={14} /> Help <kbd>Ctrl</kbd><kbd>K</kbd>
      </button>
    </header>

    <section class="views">
      <div class="view" class:hidden={view !== "connect"}><ConnectView onsessionconnected={() => (view = "workbench")} /></div>
      <div class="view" class:hidden={view !== "workbench"}><WorkspaceView visible={view === "workbench"} onedit={() => (view = "script")} /></div>
      <div class="view" class:hidden={view !== "watch"}><WatchView compact={app.narrow} /></div>
      <div class="view" class:hidden={view !== "scope"}><ScopeView visible={view === "scope"} /></div>
        <div class="view" class:hidden={view !== "script"}><ScriptView /></div>
      <div class="view" class:hidden={view !== "settings"}><SettingsView /></div>
    </section>
  </main>
</div>

<VariablePicker />
<CommandPalette bind:open={paletteOpen} {commands} />
<FileBrowser />
<Toasts />
<Tour />
<UpdateDialog />

<style>
  .shell {
    display: flex;
    height: 100%;
  }

  .nav {
    width: 76px;
    flex: none;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    padding: 10px 6px;
    background: var(--bg-elev);
    border-right: 1px solid var(--border);
  }

  .logo {
    margin-bottom: 12px;
  }

  .navbtn {
    flex-direction: column;
    height: 56px;
    width: 64px;
    gap: 3px;
    border: 0;
    background: transparent;
    color: var(--text-dim);
    font-size: 11px;
    border-radius: 8px;
  }

  .navbtn:hover {
    color: var(--text);
  }

  .navbtn.on {
    color: var(--text);
    background: var(--accent-soft);
    box-shadow: inset 3px 0 0 var(--accent);
  }

  main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
  }

  .topbar {
    display: flex;
    align-items: center;
    gap: 10px;
    height: 48px;
    padding: 0 16px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-elev);
  }

  .title {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }

  .session {
    font-weight: 600;
  }

  /* Save / Revert of the session: easy to see and to hit */
  .sessionbtn {
    width: 32px;
    height: 30px;
  }

  .sessionbtn:disabled {
    opacity: 0.35;
  }

  .modified {
    color: var(--warn);
    font-size: 14px;
    margin-left: -2px;
  }

  .statusbtn {
    cursor: pointer;
    height: 26px;
    padding: 0 10px;
    border-radius: 13px;
  }

  .banner {
    display: flex;
    align-items: center;
    gap: 8px;
    color: var(--warn);
    font-size: 13px;
  }

  .views {
    flex: 1;
    min-height: 0;
    position: relative;
  }

  .view {
    position: absolute;
    inset: 0;
    overflow: auto;
  }

  .view.hidden {
    visibility: hidden;
    pointer-events: none;
  }

  @media (max-width: 760px) {
    .shell {
      flex-direction: column-reverse;
    }

    .nav {
      width: 100%;
      height: 60px;
      flex-direction: row;
      padding: 2px 4px calc(2px + env(safe-area-inset-bottom));
      border-right: 0;
      border-top: 1px solid var(--border);
      overflow-x: auto;
      gap: 0;
    }

    .nav .logo,
    .nav .grow {
      display: none;
    }

    .navbtn {
      height: 54px;
      min-width: 58px;
      width: auto;
      flex: 1 0 auto;
      font-size: 10px;
    }

    .navbtn.on {
      box-shadow: inset 0 3px 0 var(--accent);
    }

    .topbar {
      height: auto;
      min-height: 44px;
      padding: 6px 10px;
      flex-wrap: wrap;
      gap: 6px;
    }

    .topbar kbd,
    .banner {
      font-size: 12px;
    }

    .topbar kbd {
      display: none;
    }
  }
</style>
