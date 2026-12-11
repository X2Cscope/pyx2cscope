// Restore of the dashboard: write back every value changed since Read/write was switched on (the backend
// keeps the originals), then switch to Read only. Used by the header button and the Restore widget.
import { api, errorText } from "../lib/api";
import { app, toast } from "../lib/state.svelte";

/** Number of variables changed since Read/write was switched on. */
export function changedCount(): number {
  return app.dashboard?.changed.length ?? 0;
}

export async function restoreValues(ask = true): Promise<void> {
  const n = changedCount();
  if (!n) return;
  const names = (app.dashboard?.changed ?? []).map((k) => k.split(":").slice(1).join(":"));
  if (ask && !confirm(`Restore ${n} value${n === 1 ? "" : "s"}?\n\n${names.join(", ")}\n\n`
    + "They are written back to the values they had before the dashboard changed them; then the dashboard is read only.")) return;
  try {
    const result = await api.post("/api/dashboard/restore");
    toast(result.restored.length ? `Restored ${result.restored.join(", ")}` : "Nothing to restore", "success");
  } catch (e) {
    toast(errorText(e), "error");
  }
}
