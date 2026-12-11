<script lang="ts" module>
  import { api, errorText } from "../lib/api";
  import { app, toast } from "../lib/state.svelte";

  export async function installUpdate() {
    try {
      app.update = await api.post("/api/update/install");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  export async function restartApp() {
    try {
      await api.post("/api/update/restart");
    } catch (e) {
      toast(errorText(e), "error");
    }
  }

  export async function updateSettings(changes: { interval?: string; auto_install?: boolean; skipped?: string }) {
    try {
      app.update = await api.put("/api/update/settings", changes);
    } catch (e) {
      toast(errorText(e), "error");
    }
  }
</script>

<script lang="ts">
  // Offers a newer pyX2Cscope (found by the check at start): install now, later, or skip this version.
  // The first time it also asks whether updates may be installed automatically.
  import Icon from "./Icon.svelte";
  import Modal from "./Modal.svelte";

  let dismissed = $state("");          // "Later" hides the dialog until the next start
  let auto = $state(false);

  const u = $derived(app.update);
  const local = $derived(app.info?.local !== false);
  const open = $derived(!!u && local && u.offer && u.latest !== dismissed && u.state !== "installed" && u.state !== "installing");
  const done = $derived(!!u && local && u.state === "installed" && dismissed !== `done-${u.latest}`);

  $effect(() => {
    if (u) auto = u.auto_install;
  });

  async function install() {
    if (!u?.asked || auto !== u.auto_install) await updateSettings({ auto_install: auto });
    await installUpdate();
  }

  async function later() {
    if (!u?.asked || auto !== u.auto_install) await updateSettings({ auto_install: auto });
    dismissed = u?.latest ?? "";
  }

  async function skip() {
    await updateSettings({ skipped: u?.latest ?? "", auto_install: auto });
  }
</script>

{#if open && u}
  <Modal title="pyX2Cscope {u.latest} is available" onclose={later} width={480}>
    <div class="col body">
      <div>You have version <b>{u.current}</b>. <button class="link" onclick={() => window.open(u.url, "_blank")}>What's new</button></div>
      {#if u.kind === "dev"}
        <div class="dim">This pyX2Cscope runs from a source checkout: update it with <span class="mono">git pull</span>.</div>
      {:else if !u.installable}
        <div class="dim">There is no download for this system in the release: get it from the release page.</div>
      {:else if u.kind === "exe"}
        <div class="dim">The new version is downloaded now and installed when you close pyX2Cscope; it then starts again.</div>
      {:else}
        <div class="dim">It is installed with pip into the Python that runs pyX2Cscope; restart pyX2Cscope to use it.</div>
      {/if}
      {#if u.kind !== "dev"}
        <label class="row auto"><input type="checkbox" bind:checked={auto} /> Install updates automatically in the future</label>
        <div class="dim small">Settings › Updates: how often to check (every start, week, month, never).</div>
      {/if}
    </div>
    {#snippet footer()}
      <button class="ghost" onclick={skip}>Skip this version</button>
      <span class="grow"></span>
      <button onclick={later}>Later</button>
      {#if u.installable}
        <button class="primary" onclick={install}><Icon name="download" /> Install {u.latest}</button>
      {:else}
        <button class="primary" onclick={() => window.open(u.url, "_blank")}>Open the release page</button>
      {/if}
    {/snippet}
  </Modal>
{/if}

{#if done && u}
  <Modal title="Update installed" onclose={() => (dismissed = `done-${u.latest}`)} width={440}>
    <div class="col body"><div>{u.message}</div></div>
    {#snippet footer()}
      <span class="grow"></span>
      <button onclick={() => (dismissed = `done-${u.latest}`)}>Later</button>
      {#if u.can_restart}<button class="primary" onclick={restartApp}><Icon name="refresh" /> Restart now</button>{/if}
    {/snippet}
  </Modal>
{/if}

<style>
  .body {
    gap: 10px;
  }

  .auto {
    gap: 8px;
    margin-top: 6px;
  }

  .small {
    font-size: 12px;
  }

  .link {
    border: 0;
    background: none;
    padding: 0;
    height: auto;
    color: var(--accent);
    text-decoration: underline;
    cursor: pointer;
  }
</style>
