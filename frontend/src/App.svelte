<script lang="ts">
  import { onMount } from "svelte";
  import FileBrowser from "./components/FileBrowser.svelte";
  import Icon from "./components/Icon.svelte";
  import Toasts from "./components/Toasts.svelte";
  import VariablePicker from "./components/VariablePicker.svelte";
  import { api, errorText } from "./lib/api";
  import { basename } from "./lib/files.svelte";
  import { pickVariables } from "./lib/picker.svelte";
  import { app, startApp, toast } from "./lib/state.svelte";
  import ConnectView from "./views/ConnectView.svelte";
  import ScopeView from "./views/ScopeView.svelte";
  import ScriptView from "./views/ScriptView.svelte";
  import SettingsView from "./views/SettingsView.svelte";
  import StreamView from "./views/StreamView.svelte";
  import WatchView from "./views/WatchView.svelte";
  import WorkbenchView from "./views/WorkbenchView.svelte";

  type ViewName = "connect" | "workbench" | "watch" | "scope" | "stream" | "script" | "settings";
  const views: { id: ViewName; label: string; icon: string; key: string }[] = [
    { id: "connect", label: "Connect", icon: "plug", key: "1" },
    { id: "workbench", label: "Workbench", icon: "grid", key: "2" },
    { id: "watch", label: "Watch", icon: "eye", key: "3" },
    { id: "scope", label: "Scope", icon: "scope", key: "4" },
    { id: "stream", label: "Stream", icon: "stream", key: "5" },
    { id: "script", label: "Script", icon: "code", key: "6" },
  ];
  let view = $state<ViewName>((localStorage.getItem("pyx2cscope-view") as ViewName) || "connect");
  let reloading = $state(false);

  $effect(() => localStorage.setItem("pyx2cscope-view", view));

  onMount(() => {
    startApp().catch((e) => toast(errorText(e), "error"));
  });

  function keydown(event: KeyboardEvent) {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      addToWatch();
    } else if (event.altKey && /^[1-6]$/.test(event.key)) {
      event.preventDefault();
      view = views[Number(event.key) - 1].id;
    }
  }

  async function addToWatch() {
    const picked = await pickVariables({ title: "Add to watch", multiple: true });
    for (const p of picked) {
      try {
        await api.post("/api/watch/items", { name: p.name, sfr: p.sfr });
      } catch (e) {
        toast(errorText(e), "error");
      }
    }
    if (picked.length) view = "watch";
  }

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
    <div class="logo" title="pyX2Cscope {app.info?.version ?? ''}">
      <img src="/logo.png" width="36" height="36" alt="pyX2Cscope" />
    </div>
    {#each views as v (v.id)}
      <button class="navbtn" class:on={view === v.id} onclick={() => (view = v.id)} title="{v.label} (Alt+{v.key})">
        <Icon name={v.icon} size={20} />
        <span>{v.label}</span>
      </button>
    {/each}
    <span class="grow"></span>
    <button class="navbtn" onclick={openDashboard} title="Open the dashboard (own window)">
      <Icon name="external" size={20} /><span>Dashboard</span>
    </button>
    <button class="navbtn" class:on={view === "settings"} onclick={() => (view = "settings")} title="Settings, access from other computers">
      <Icon name="gear" size={20} /><span>Settings</span>
    </button>
  </aside>

  <main>
    <header class="topbar">
      <div class="title">
        <span class="session">{status?.session_name || "Untitled session"}</span>
        {#if status?.session_path}<span class="dim path" title={status.session_path}>{basename(status.session_path)}</span>{/if}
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
      <button class="badge {status?.connected ? 'ok' : ''} statusbtn" onclick={() => (view = "connect")} title="Connection">
        <span class="dot"></span>{deviceText}
      </button>
      {#if status?.connected && status.streaming}<span class="badge" title="The firmware supports scope streaming">streaming ready</span>{/if}
      <button class="ghost small" onclick={addToWatch} title="Search a variable and add it to the watch list">
        <Icon name="search" size={14} /> <kbd>Ctrl</kbd><kbd>K</kbd>
      </button>
    </header>

    <section class="views">
      <div class="view" class:hidden={view !== "connect"}><ConnectView /></div>
      <div class="view" class:hidden={view !== "workbench"}><WorkbenchView visible={view === "workbench"} onedit={() => (view = "script")} /></div>
      <div class="view" class:hidden={view !== "watch"}><WatchView compact={app.narrow} /></div>
      <div class="view" class:hidden={view !== "scope"}><ScopeView visible={view === "scope"} /></div>
      <div class="view" class:hidden={view !== "stream"}><StreamView visible={view === "stream"} /></div>
      <div class="view" class:hidden={view !== "script"}><ScriptView /></div>
      <div class="view" class:hidden={view !== "settings"}><SettingsView /></div>
    </section>
  </main>
</div>

<VariablePicker />
<FileBrowser />
<Toasts />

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
    align-items: baseline;
    gap: 10px;
    min-width: 0;
  }

  .session {
    font-weight: 600;
  }

  .path {
    font-size: 12px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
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

    .topbar .path,
    .topbar kbd,
    .banner {
      font-size: 12px;
    }

    .topbar .path,
    .topbar kbd {
      display: none;
    }
  }
</style>
