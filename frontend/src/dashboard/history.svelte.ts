// Recent values of the dashboard variables, for sparklines, trends and X-Y plots. The buffers are plain
// arrays (not reactive, they are large); `historyTick.n` changes after every update so widgets redraw.

const MAX_POINTS = 36_000;          // one hour at the default poll rate of 10 Hz
const TRIM_EXTRA = 2_000;

interface Buffer {
  t: number[];
  v: number[];
}

const buffers = new Map<string, Buffer>();
export const historyTick = $state({ n: 0 });

/** Add the values of one dashboard poll (`time` in seconds). */
export function addValues(time: number, values: Record<string, unknown>) {
  for (const [key, value] of Object.entries(values)) {
    if (typeof value !== "number") continue;
    let buffer = buffers.get(key);
    if (!buffer) buffers.set(key, (buffer = { t: [], v: [] }));
    buffer.t.push(time);
    buffer.v.push(value);
    if (buffer.t.length > MAX_POINTS + TRIM_EXTRA) {
      buffer.t.splice(0, TRIM_EXTRA);
      buffer.v.splice(0, TRIM_EXTRA);
    }
  }
  historyTick.n++;
}

/** The last `count` values of a variable. */
export function lastValues(key: string, count: number): number[] {
  const buffer = buffers.get(key);
  return buffer ? buffer.v.slice(-count) : [];
}

/** Times and values of a variable since `since` (seconds). */
export function since(key: string, since: number): Buffer {
  const buffer = buffers.get(key);
  if (!buffer) return { t: [], v: [] };
  let i = buffer.t.length;
  while (i > 0 && buffer.t[i - 1] >= since) i--;
  return { t: buffer.t.slice(i), v: buffer.v.slice(i) };
}

/** Pairs of the last `count` polls in which both variables have a value. */
export function pairs(keyX: string, keyY: string, count: number): { x: number[]; y: number[] } {
  const bx = buffers.get(keyX);
  const by = buffers.get(keyY);
  if (!bx || !by) return { x: [], y: [] };
  // both are added in the same poll: align them by time from the end
  const x: number[] = [];
  const y: number[] = [];
  let i = bx.t.length - 1;
  let j = by.t.length - 1;
  while (i >= 0 && j >= 0 && x.length < count) {
    if (bx.t[i] === by.t[j]) {
      x.push(bx.v[i--]);
      y.push(by.v[j--]);
    } else if (bx.t[i] > by.t[j]) i--;
    else j--;
  }
  return { x: x.reverse(), y: y.reverse() };
}
