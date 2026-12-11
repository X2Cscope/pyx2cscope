// Guided tours: an overlay highlights one element after the other and explains it in a small bubble.
// Elements are found by their `data-tour` attribute; steps whose element is not shown are skipped.

export interface TourStep {
  /** Value of the `data-tour` attribute of the element to highlight. */
  target: string;
  title: string;
  text: string;
  /** Keyboard shortcut shown in the bubble, e.g. "Alt+1". */
  keys?: string;
}

export const tour = $state({
  open: false,
  name: "",
  steps: [] as TourStep[],
  index: 0,
});

const SEEN_KEY = "pyx2cscope-tours-seen";

/** Start a tour; `name` is remembered as seen when it ends. */
export function startTour(name: string, steps: TourStep[]) {
  const shown = steps.filter((s) => findTarget(s.target));
  if (!shown.length) return;
  tour.name = name;
  tour.steps = shown;
  tour.index = 0;
  tour.open = true;
}

export function endTour() {
  if (tour.open && tour.name) markSeen(tour.name);
  tour.open = false;
}

export function tourSeen(name: string): boolean {
  return seen().includes(name);
}

function seen(): string[] {
  try {
    const list = JSON.parse(localStorage.getItem(SEEN_KEY) || "[]");
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

function markSeen(name: string) {
  if (!tourSeen(name)) localStorage.setItem(SEEN_KEY, JSON.stringify([...seen(), name]));
}

/** The element of a step, if it is on screen (not hidden, not of zero size). */
export function findTarget(target: string): HTMLElement | null {
  for (const el of document.querySelectorAll<HTMLElement>(`[data-tour="${CSS.escape(target)}"]`)) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden") return el;
  }
  return null;
}
