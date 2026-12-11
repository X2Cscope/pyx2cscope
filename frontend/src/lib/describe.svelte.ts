// Cache of variable descriptions (type, range, enum, bitfield) from /api/variable, per variable file.
// describe() may be called while rendering: it only changes state asynchronously.

import { api } from "./api";
import { app, valueKey } from "./state.svelte";
import type { VariableDescription } from "./types";

export const descriptions = $state<Record<string, VariableDescription | null>>({});
const pending = new Set<string>();

export function describe(name: string, sfr: boolean): VariableDescription | null {
  if (!app.status?.connected) return null;
  const key = `${app.status.params.elf_file}|${valueKey(name, sfr)}`;
  if (!(key in descriptions) && !pending.has(key)) {
    pending.add(key);
    api.get<VariableDescription>("/api/variable", { name, sfr })
      .then((d) => (descriptions[key] = d))
      .catch(() => (descriptions[key] = null))
      .finally(() => pending.delete(key));
  }
  return descriptions[key] ?? null;
}

export function enumName(d: VariableDescription | null, value: any): string | null {
  if (!d || !d.enum || value === null || value === undefined) return null;
  for (const [name, v] of Object.entries(d.enum)) if (v === value) return name;
  return null;
}
