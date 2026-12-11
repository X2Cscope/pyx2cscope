// Every step of a tour must point at a `data-tour` marker that exists in the Svelte sources.
import { describe, expect, it } from "vitest";
import { NAVIGATION_TOUR } from "./tours";

const SOURCES = import.meta.glob("../**/*.svelte", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const VIEW_IDS = ["connect", "workbench", "watch", "scope", "script"];   // nav-{v.id} in App.svelte
const MAX_TEXT = 260;

function markers(): Set<string> {
  const found = new Set<string>();
  for (const text of Object.values(SOURCES)) {
    for (const m of text.matchAll(/data-tour="([^"]+)"/g)) {
      if (m[1] === "nav-{v.id}") VIEW_IDS.forEach((id) => found.add(`nav-${id}`));
      else found.add(m[1]);
    }
  }
  return found;
}

describe("tours", () => {
  it("point at existing markers", () => {
    const known = markers();
    expect(known.size).toBeGreaterThan(0);
    expect(NAVIGATION_TOUR.map((s) => s.target).filter((t) => !known.has(t))).toEqual([]);
  });

  it("have short texts", () => {
    for (const step of NAVIGATION_TOUR) expect(step.text.length, step.target).toBeLessThanOrEqual(MAX_TEXT);
  });
});
