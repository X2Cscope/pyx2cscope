<script lang="ts">
  // Overlay of a guided tour (lib/tour.svelte.ts): dims the window except the current element and shows
  // a bubble next to it. Keys: → / Enter next, ← back, Esc ends.
  import { onDestroy } from "svelte";
  import { endTour, findTarget, tour } from "../lib/tour.svelte";

  const PAD = 6;           // space around the highlighted element
  const GAP = 12;          // distance of the bubble from it
  const MARGIN = 8;        // distance of the bubble from the window edge

  let rect = $state<DOMRect | null>(null);
  let bubbleW = $state(320);
  let bubbleH = $state(140);
  let next: HTMLButtonElement | undefined = $state();
  let frame = 0;

  const step = $derived(tour.open ? tour.steps[tour.index] : null);
  const last = $derived(tour.index >= tour.steps.length - 1);

  // follow the element while the tour is open (scrolling, resizing, layout changes)
  function track() {
    const el = step ? findTarget(step.target) : null;
    const r = el?.getBoundingClientRect() ?? null;
    if (!r) rect = null;
    else if (!rect || r.x !== rect.x || r.y !== rect.y || r.width !== rect.width || r.height !== rect.height) rect = r;
    frame = requestAnimationFrame(track);
  }

  $effect(() => {
    if (!tour.open) return;
    const el = step ? findTarget(step.target) : null;
    if (!el) {
      move(1);                 // the element disappeared since the tour started
      return;
    }
    el.scrollIntoView({ block: "nearest", inline: "nearest" });
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(track);
    requestAnimationFrame(() => next?.focus());
    return () => cancelAnimationFrame(frame);
  });

  onDestroy(() => cancelAnimationFrame(frame));

  function move(delta: number) {
    let i = tour.index + delta;
    while (i >= 0 && i < tour.steps.length && !findTarget(tour.steps[i].target)) i += delta;
    if (i < 0) return;
    if (i >= tour.steps.length) endTour();
    else tour.index = i;
  }

  function keydown(event: KeyboardEvent) {
    if (!tour.open) return;
    const handled: Record<string, () => void> = {
      ArrowRight: () => move(1), Enter: () => move(1), ArrowLeft: () => move(-1), Escape: endTour,
    };
    const action = handled[event.key];
    if (!action) return;
    event.preventDefault();
    event.stopPropagation();
    action();
  }

  // the bubble goes right of the element, else below, above or left; always inside the window
  const position = $derived.by(() => {
    if (!rect) return { left: 0, top: 0 };
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const clampX = (x: number) => Math.max(MARGIN, Math.min(vw - bubbleW - MARGIN, x));
    const clampY = (y: number) => Math.max(MARGIN, Math.min(vh - bubbleH - MARGIN, y));
    const midY = rect.top + rect.height / 2 - bubbleH / 2;
    const midX = rect.left + rect.width / 2 - bubbleW / 2;
    if (rect.right + PAD + GAP + bubbleW + MARGIN <= vw) return { left: rect.right + PAD + GAP, top: clampY(midY) };
    if (rect.bottom + PAD + GAP + bubbleH + MARGIN <= vh) return { left: clampX(midX), top: rect.bottom + PAD + GAP };
    if (rect.top - PAD - GAP - bubbleH >= MARGIN) return { left: clampX(midX), top: rect.top - PAD - GAP - bubbleH };
    return { left: clampX(rect.left - PAD - GAP - bubbleW), top: clampY(midY) };
  });
</script>

<svelte:window onkeydowncapture={keydown} />

{#if tour.open && step}
  <!-- clicks outside the bubble do nothing: the tour is ended with Skip, Done or Esc -->
  <div class="blocker"></div>
  {#if rect}
    <div class="spot" style:left="{rect.left - PAD}px" style:top="{rect.top - PAD}px"
      style:width="{rect.width + 2 * PAD}px" style:height="{rect.height + 2 * PAD}px"></div>
  {/if}
  <div class="bubble" role="dialog" aria-live="polite" aria-label={step.title}
    bind:clientWidth={bubbleW} bind:clientHeight={bubbleH} style:left="{position.left}px" style:top="{position.top}px">
    <div class="head">
      <b>{step.title}</b>
      {#if step.keys}<kbd>{step.keys}</kbd>{/if}
    </div>
    <p>{step.text}</p>
    <div class="foot">
      <span class="dim count">{tour.index + 1} / {tour.steps.length}</span>
      <span class="grow"></span>
      {#if !last}<button class="ghost small" onclick={endTour}>Skip</button>{/if}
      <button class="small" onclick={() => move(-1)} disabled={tour.index === 0}>Back</button>
      <button class="small primary" bind:this={next} onclick={() => move(1)}>{last ? "Done" : "Next"}</button>
    </div>
  </div>
{/if}

<style>
  .blocker {
    position: fixed;
    inset: 0;
    z-index: 1000;
  }

  .spot {
    position: fixed;
    z-index: 1001;
    border-radius: 10px;
    box-shadow: 0 0 0 2px var(--accent), 0 0 0 9999px rgba(0, 0, 0, 0.55);
    pointer-events: none;
    transition: left 0.2s, top 0.2s, width 0.2s, height 0.2s;
  }

  .bubble {
    position: fixed;
    z-index: 1002;
    width: min(320px, calc(100vw - 16px));
    padding: 12px 14px 10px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--bg-elev);
    color: var(--text);
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
    transition: left 0.2s, top 0.2s;
  }

  .head {
    display: flex;
    align-items: center;
    gap: 8px;
    justify-content: space-between;
  }

  p {
    margin: 6px 0 10px;
    font-size: 13px;
    line-height: 1.45;
  }

  .foot {
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .count {
    font-size: 12px;
  }

  .grow {
    flex: 1;
  }
</style>
