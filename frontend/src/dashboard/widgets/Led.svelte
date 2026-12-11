<script lang="ts">
  // Status lamp: on when the value is not zero, at or above a threshold, or when a bit is set.
  import { propNumber } from "../registry";

  let { value, props }: { value: unknown; props: Record<string, any> } = $props();

  const on = $derived.by(() => {
    const v = typeof value === "number" ? value : typeof value === "boolean" ? Number(value) : NaN;
    if (Number.isNaN(v)) return false;
    let state = v !== 0;
    if (props.mode === "above") state = v >= (propNumber(props, "threshold") ?? 0);
    else if (props.mode === "bit") state = ((Math.trunc(v) >>> Math.max(0, propNumber(props, "bit") ?? 0)) & 1) === 1;
    return props.invert ? !state : state;
  });
  const onColor = $derived(props.on_color || "var(--ok)");
  const offColor = $derived(props.off_color || "var(--border)");
  const text = $derived(on ? props.on_text || "ON" : props.off_text || "OFF");
</script>

<div class="wrap">
  <div class="lamp" class:on class:blink={on && props.blink}
    style:background={on ? onColor : offColor} style:box-shadow={on ? `0 0 18px ${onColor}` : "none"}></div>
  <span class="text" class:dim={!on}>{value === null || value === undefined ? "–" : text}</span>
</div>

<style>
  .wrap {
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 12px;
    min-height: 0;
  }

  .lamp {
    width: min(44px, 60%);
    aspect-ratio: 1;
    border-radius: 50%;
    flex: none;
    transition: background 0.15s, box-shadow 0.15s;
  }

  .blink {
    animation: blink 1s steps(2, start) infinite;
  }

  @keyframes blink {
    to {
      opacity: 0.25;
    }
  }

  .text {
    font-weight: 600;
    font-size: 15px;
  }
</style>
