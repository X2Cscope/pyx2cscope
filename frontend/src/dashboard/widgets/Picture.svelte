<script lang="ts">
  // SVG picture embedded in the dashboard. Shown as an <img>, so scripts in the SVG never run.
  let { props, editing }: { props: Record<string, any>; editing: boolean } = $props();

  const source = $derived(typeof props.svg === "string" && props.svg ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(props.svg)}` : "");
  const opacity = $derived(Math.max(0, Math.min(100, Number(props.opacity ?? 100))) / 100);
</script>

{#if source}
  <img src={source} alt="" draggable="false" style:object-fit={props.fit || "contain"} style:opacity />
{:else if editing}
  <div class="placeholder dim">Choose an SVG file in the settings.</div>
{/if}

<style>
  img {
    width: 100%;
    height: 100%;
    display: block;
    pointer-events: none;
    user-select: none;
  }

  .placeholder {
    height: 100%;
    display: grid;
    place-items: center;
    border: 2px dashed var(--border);
    border-radius: 8px;
    font-size: 12px;
  }
</style>
