// Stream samples in the browser: decoding of the binary messages (pyx2cscope/app/streaming.py) and a
// growing recording with min/max reduction for drawing (at most two points per pixel, peaks stay visible).

export const STREAM_MAGIC = "XST1";
const HEADER_BYTES = 24;
const GAP_BYTES = 8;

export interface StreamMessage {
  seq: number;
  time: Float64Array;
  channels: Float64Array[];
  gaps: [number, number][];
}

export function decodeStreamMessage(buffer: ArrayBuffer): StreamMessage | null {
  if (buffer.byteLength < HEADER_BYTES) return null;
  const view = new DataView(buffer);
  const magic = String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3));
  if (magic !== STREAM_MAGIC) return null;
  const seq = view.getUint32(4, true);
  const n = view.getUint32(8, true);
  const nch = view.getUint32(12, true);
  const ngaps = view.getUint32(16, true);
  let pos = HEADER_BYTES;
  const gaps: [number, number][] = [];
  for (let i = 0; i < ngaps; i++) {
    gaps.push([view.getUint32(pos, true), view.getUint32(pos + 4, true)]);
    pos += GAP_BYTES;
  }
  const time = new Float64Array(buffer.slice(pos, pos + 8 * n));
  pos += 8 * n;
  const channels: Float64Array[] = [];
  for (let c = 0; c < nch; c++) {
    channels.push(new Float64Array(buffer.slice(pos, pos + 8 * n)));
    pos += 8 * n;
  }
  return { seq, time, channels, gaps };
}

export interface PlotSeries {
  x: number[];
  y: (number | null)[][];
}

const INITIAL_CAPACITY = 1 << 16;

/** Binary search: first index with t[i] >= value in t[start, end). */
export function lowerBound(t: Float64Array, value: number, start: number, end: number): number {
  let lo = start;
  let hi = end;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (t[mid] < value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

export class StreamBuffer {
  channels: string[];
  maxSeconds: number | null;
  private t: Float64Array;
  private v: Float32Array[];
  private start = 0;
  private end = 0;
  gapTimes: number[] = [];
  totalLost = 0;

  constructor(channels: string[], maxSeconds: number | null = 600) {
    this.channels = channels;
    this.maxSeconds = maxSeconds;
    this.t = new Float64Array(INITIAL_CAPACITY);
    this.v = channels.map(() => new Float32Array(INITIAL_CAPACITY));
  }

  get length(): number {
    return this.end - this.start;
  }

  get tStart(): number {
    return this.length ? this.t[this.start] : 0;
  }

  get tEnd(): number {
    return this.length ? this.t[this.end - 1] : 0;
  }

  private reserve(n: number) {
    if (this.end + n <= this.t.length) return;
    const used = this.length;
    let capacity = this.t.length;
    while (used + n > capacity) capacity *= 2;
    const t = new Float64Array(capacity);
    t.set(this.t.subarray(this.start, this.end));
    this.t = t;
    this.v = this.v.map((old) => {
      const next = new Float32Array(capacity);
      next.set(old.subarray(this.start, this.end));
      return next;
    });
    this.end = used;
    this.start = 0;
  }

  append(message: StreamMessage) {
    const n = message.time.length;
    if (!n) return;
    this.reserve(n);
    this.t.set(message.time, this.end);
    for (let c = 0; c < this.channels.length; c++) {
      const values = message.channels[c];
      if (values) this.v[c].set(values, this.end);
    }
    for (const [index, lost] of message.gaps) {
      this.gapTimes.push(message.time[index]);
      this.totalLost += lost;
    }
    this.end += n;
    if (this.maxSeconds && this.length) {
      const limit = this.tEnd - this.maxSeconds;
      if (this.t[this.start] < limit) {
        this.start = lowerBound(this.t, limit, this.start, this.end);
        while (this.gapTimes.length && this.gapTimes[0] < this.t[this.start]) this.gapTimes.shift();
      }
    }
  }

  clear() {
    this.start = this.end = 0;
    this.gapTimes = [];
    this.totalLost = 0;
  }

  /** Data of [t0, t1] reduced to about maxPoints points (min and max per bucket); null breaks lines at gaps. */
  window(t0: number, t1: number, maxPoints = 2000): PlotSeries {
    const i0 = Math.max(this.start, lowerBound(this.t, t0, this.start, this.end) - 1);
    const i1 = Math.min(this.end, lowerBound(this.t, t1, this.start, this.end) + 1);
    const count = i1 - i0;
    const x: number[] = [];
    const y: (number | null)[][] = this.channels.map(() => []);
    if (count <= 0) return { x, y };
    const gaps = this.gapTimes.filter((g) => g >= this.t[i0] && g <= this.t[i1 - 1]);
    let gi = 0;
    const pushGap = (time: number) => {
      x.push(time);
      for (const series of y) series.push(null);
    };
    if (count <= maxPoints) {
      for (let i = i0; i < i1; i++) {
        while (gi < gaps.length && gaps[gi] < this.t[i]) gi++;
        if (gi < gaps.length && gaps[gi] === this.t[i]) {
          if (i > i0) pushGap((this.t[i - 1] + this.t[i]) / 2);
          gi++;
        }
        x.push(this.t[i]);
        for (let c = 0; c < y.length; c++) y[c].push(this.v[c][i]);
      }
      return { x, y };
    }
    const bucket = Math.ceil((2 * count) / maxPoints);
    for (let b = i0; b < i1; b += bucket) {
      const e = Math.min(i1, b + bucket);
      const tm = this.t[b];
      const tM = this.t[e - 1];
      let gapInBucket = false;
      while (gi < gaps.length && gaps[gi] <= tM) {
        gapInBucket = true;
        gi++;
      }
      if (gapInBucket && b > i0) pushGap((this.t[b - 1] + tm) / 2);
      x.push(tm, tM);
      for (let c = 0; c < y.length; c++) {
        const values = this.v[c];
        let mn = Infinity;
        let mx = -Infinity;
        let imn = b;
        let imx = b;
        for (let i = b; i < e; i++) {
          const value = values[i];
          if (value < mn) {
            mn = value;
            imn = i;
          }
          if (value > mx) {
            mx = value;
            imx = i;
          }
        }
        // keep the time order of min and max, so the line goes the way the signal went
        if (imn <= imx) y[c].push(mn, mx);
        else y[c].push(mx, mn);
      }
    }
    return { x, y };
  }

  /** The whole recording, coarse. */
  overview(maxPoints = 1200): PlotSeries {
    return this.window(this.tStart, this.tEnd, maxPoints);
  }

  /** All samples (for CSV export in the browser). */
  arrays(): { t: Float64Array; v: Float32Array[] } {
    return { t: this.t.subarray(this.start, this.end), v: this.v.map((v) => v.subarray(this.start, this.end)) };
  }
}
