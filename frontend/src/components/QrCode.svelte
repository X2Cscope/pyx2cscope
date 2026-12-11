<script lang="ts">
  // QR code of a text (an address for phones), drawn as SVG.
  import qrcode from "qrcode-generator";

  let { text, size = 260 }: { text: string; size?: number } = $props();

  const QUIET = 2; // modules of white border, so phone cameras find the code

  const shape = $derived.by(() => {
    const qr = qrcode(0, "M");
    qr.addData(text);
    qr.make();
    const n = qr.getModuleCount();
    let d = "";
    for (let row = 0; row < n; row++) {
      for (let col = 0; col < n; col++) {
        if (qr.isDark(row, col)) d += `M${col + QUIET},${row + QUIET}h1v1h-1z`;
      }
    }
    return { d, total: n + 2 * QUIET };
  });
</script>

<svg class="qr" width={size} height={size} viewBox="0 0 {shape.total} {shape.total}" shape-rendering="crispEdges"
  role="img" aria-label="QR code of {text}">
  <rect width={shape.total} height={shape.total} fill="#fff" />
  <path d={shape.d} fill="#000" />
</svg>

<style>
  .qr {
    border-radius: 8px;
    display: block;
  }
</style>
