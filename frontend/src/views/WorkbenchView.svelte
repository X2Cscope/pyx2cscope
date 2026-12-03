<script lang="ts">
  // Watch and scope on one screen, with a script bar: change a variable and see the effect in the scope.
  import ScriptBar from "../components/ScriptBar.svelte";
  import ScopeView from "./ScopeView.svelte";
  import WatchView from "./WatchView.svelte";

  let { visible, onedit }: { visible: boolean; onedit: () => void } = $props();

  const MIN_FRACTION = 0.15;
  const MAX_FRACTION = 0.8;
  let fraction = $state(Number(localStorage.getItem("pyx2cscope-workbench-split")) || 0.38);
  let area: HTMLDivElement | undefined = $state();
  let dragging = false;

  function down(event: PointerEvent) {
    dragging = true;
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
  }

  function move(event: PointerEvent) {
    if (!dragging || !area) return;
    const rect = area.getBoundingClientRect();
    fraction = Math.min(MAX_FRACTION, Math.max(MIN_FRACTION, (event.clientY - rect.top) / rect.height));
  }

  function up() {
    if (!dragging) return;
    dragging = false;
    localStorage.setItem("pyx2cscope-workbench-split", String(fraction));
  }
</script>

<div class="bench">
  <div class="script"><ScriptBar {onedit} /></div>
  <div class="area" bind:this={area}>
    <div class="watch" style:flex-basis="{fraction * 100}%"><WatchView compact /></div>
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div class="divider" onpointerdown={down} onpointermove={move} onpointerup={up} title="Drag to resize"></div>
    <div class="scope"><ScopeView {visible} /></div>
  </div>
</div>

<style>
  .bench {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 640px;
  }

  .script {
    padding: 10px 12px 0;
  }

  .area {
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  .watch {
    flex-grow: 0;
    flex-shrink: 0;
    min-height: 0;
    overflow: hidden;
  }

  .divider {
    height: 7px;
    flex: none;
    cursor: ns-resize;
    background: var(--border);
    opacity: 0.6;
  }

  .divider:hover {
    opacity: 1;
    background: var(--info);
  }

  .scope {
    flex: 1;
    min-height: 0;
  }

  .scope :global(.layout) {
    min-height: 0;
  }

  @media (max-width: 760px) {
    .bench {
      min-height: 0;
      height: auto;
    }

    .area {
      display: block;
    }

    .watch {
      flex-basis: auto !important;
      max-height: 45vh;
      overflow: auto;
    }

    .divider {
      display: none;
    }
  }
</style>
