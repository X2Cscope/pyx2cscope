<script lang="ts">
  // Colour choice with "default": an empty value uses the colour of the theme.
  // Not bindable on purpose: the settings may not have the key yet (undefined).
  let { value = "", fallback = "", onchange }: { value?: string; fallback?: string; onchange: (color: string) => void } = $props();

  const shown = $derived(value || fallback || "#808080");
</script>

<div class="color row">
  <input type="color" value={/^#[0-9a-f]{6}$/i.test(shown) ? shown : "#808080"} oninput={(e) => onchange(e.currentTarget.value)}
    class:unset={!value} title={value ? value : "default colour of the theme"} />
  <span class="mono small grow" class:dim={!value}>{value || "default"}</span>
  {#if value}<button class="ghost small" onclick={() => onchange("")} title="Use the default colour">default</button>{/if}
</div>

<style>
  .color {
    gap: 8px;
    height: 32px;
  }

  input[type="color"] {
    width: 34px;
    height: 26px;
    padding: 0;
    border: 1px solid var(--border);
    border-radius: 5px;
    background: none;
    cursor: pointer;
  }

  input.unset {
    opacity: 0.45;
  }

  input[type="color"]::-webkit-color-swatch-wrapper {
    padding: 2px;
  }

  input[type="color"]::-webkit-color-swatch {
    border: 0;
    border-radius: 3px;
  }

  .small {
    font-size: 12px;
  }
</style>
