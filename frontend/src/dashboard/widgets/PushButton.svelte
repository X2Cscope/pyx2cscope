<script lang="ts">
  // Push button: writes a preset value, toggles between two values, or is momentary (press / release).
  import { propNumber } from "../registry";

  let { value, title, props, enabled, onwrite }: {
    value: unknown; title: string; props: Record<string, any>; enabled: boolean;
    onwrite: (v: number, options?: { confirmed?: boolean }) => void;
  } = $props();

  const press = $derived(propNumber(props, "value") ?? 1);
  const release = $derived(propNumber(props, "release") ?? 0);
  const mode = $derived(props.mode ?? "preset");
  const active = $derived(typeof value === "number" && value === press);
  let pressed = $state(false);

  function down(event: PointerEvent) {
    if (!enabled || mode !== "momentary") return;
    pressed = true;
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    onwrite(press, { confirmed: true });     // no question while the button is held
  }

  function up() {
    if (!pressed) return;
    pressed = false;
    onwrite(release, { confirmed: true });
  }

  function click() {
    if (!enabled || mode === "momentary") return;
    onwrite(mode === "toggle" ? (active ? release : press) : press);
  }
</script>

<div class="wrap">
  <button class="push" class:active={mode !== "preset" && (active || pressed)} disabled={!enabled}
    style:--btn={props.color || "var(--accent)"} onclick={click}
    onpointerdown={down} onpointerup={up} onpointercancel={up} onlostpointercapture={up}>
    {props.text || title}
  </button>
</div>

<style>
  .wrap {
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 0;
  }

  .push {
    width: 100%;
    height: 100%;
    max-height: 72px;
    min-height: 36px;
    font-weight: 650;
    font-size: 15px;
    border: 2px solid var(--btn);
    border-radius: 10px;
    background: color-mix(in srgb, var(--btn) 12%, transparent);
    touch-action: none;
    user-select: none;
  }

  .push:active:not(:disabled),
  .push.active {
    background: var(--btn);
    color: #111;
  }
</style>
