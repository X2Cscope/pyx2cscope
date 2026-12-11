// Signal analysis of the Scope view, on the data in the browser: measurements, FFT with harmonics and
// THD, step response, math channels. Times in seconds; NaN/null values are skipped.

export type Values = ArrayLike<number | null>;

/** Measurements of one channel over the visible range. */
export interface Measurements {
  count: number;
  min: number;
  max: number;
  pp: number;
  mean: number;
  rms: number;
  acRms: number;
  /** Frequency from rising crossings of the mean (with hysteresis); NaN if fewer than two periods. */
  frequency: number;
  /** Fraction of the time above the mean (0 … 1), over whole periods. */
  duty: number;
}

const HYSTERESIS = 0.1;             // crossings need 10 % of the peak-to-peak on both sides of the mean

export function measure(t: ArrayLike<number>, v: Values): Measurements {
  let n = 0, min = Infinity, max = -Infinity, sum = 0, sum2 = 0;
  for (let i = 0; i < v.length; i++) {
    const x = v[i];
    if (x === null || !Number.isFinite(x)) continue;
    n++;
    if (x < min) min = x;
    if (x > max) max = x;
    sum += x;
    sum2 += x * x;
  }
  if (!n) return { count: 0, min: NaN, max: NaN, pp: NaN, mean: NaN, rms: NaN, acRms: NaN, frequency: NaN, duty: NaN };
  const mean = sum / n;
  const rms = Math.sqrt(sum2 / n);
  const acRms = Math.sqrt(Math.max(0, sum2 / n - mean * mean));
  const { frequency, duty } = periodic(t, v, mean, (max - min) * HYSTERESIS);
  return { count: n, min, max, pp: max - min, mean, rms, acRms, frequency, duty };
}

function periodic(t: ArrayLike<number>, v: Values, level: number, hyst: number): { frequency: number; duty: number } {
  if (!(hyst > 0)) return { frequency: NaN, duty: NaN };
  let state: 0 | 1 | -1 = 0;            // -1 below, 1 above, 0 unknown
  const rises: number[] = [];
  const falls: number[] = [];
  for (let i = 0; i < v.length; i++) {
    const x = v[i];
    if (x === null || !Number.isFinite(x)) continue;
    if (x > level + hyst && state !== 1) {
      if (state === -1) rises.push(t[i]);
      state = 1;
    } else if (x < level - hyst && state !== -1) {
      if (state === 1) falls.push(t[i]);
      state = -1;
    }
  }
  if (rises.length < 2) return { frequency: NaN, duty: NaN };
  const periods = rises.length - 1;
  const span = rises[rises.length - 1] - rises[0];
  let high = 0;
  for (let k = 0; k < periods; k++) {
    const fall = falls.find((f) => f > rises[k] && f < rises[k + 1]);
    if (fall !== undefined) high += fall - rises[k];
  }
  return { frequency: periods / span, duty: span > 0 ? high / span : NaN };
}

// ---------------------------------------------------------------------- FFT

export type WindowName = "hann" | "flattop" | "rect";

/** Window coefficients and their coherent gain (mean), for amplitude-correct spectra. */
export function windowCoefficients(name: WindowName, n: number): { w: Float64Array; gain: number } {
  const w = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const x = (2 * Math.PI * i) / Math.max(1, n - 1);
    if (name === "hann") w[i] = 0.5 - 0.5 * Math.cos(x);
    else if (name === "flattop") {
      w[i] = 0.21557895 - 0.41663158 * Math.cos(x) + 0.277263158 * Math.cos(2 * x) - 0.083578947 * Math.cos(3 * x)
        + 0.006947368 * Math.cos(4 * x);
    } else w[i] = 1;
  }
  let sum = 0;
  for (let i = 0; i < n; i++) sum += w[i];
  return { w, gain: sum / n };
}

/** In-place radix-2 FFT (re, im of length 2^k). */
function fft(re: Float64Array, im: Float64Array) {
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      [re[i], re[j]] = [re[j], re[i]];
      [im[i], im[j]] = [im[j], im[i]];
    }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const ang = (-2 * Math.PI) / len;
    const wr = Math.cos(ang), wi = Math.sin(ang);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const a = i + k, b = a + len / 2;
        const tr = re[b] * cr - im[b] * ci;
        const ti = re[b] * ci + im[b] * cr;
        re[b] = re[a] - tr;
        im[b] = im[a] - ti;
        re[a] += tr;
        im[a] += ti;
        const nr = cr * wr - ci * wi;
        ci = cr * wi + ci * wr;
        cr = nr;
      }
    }
  }
}

export interface Spectrum {
  /** Frequencies (Hz) of the bins 0 … N/2. */
  f: Float64Array;
  /** Amplitude (peak) per bin, in the units of the signal. */
  amp: Float64Array;
  df: number;
  /** Samples used (a power of two, zero-padded). */
  n: number;
}

export const MAX_FFT_POINTS = 1 << 16;

/** Amplitude spectrum of evenly spaced samples (dt). The mean is removed; NaN/null count as the mean. */
export function spectrum(v: Values, dt: number, windowName: WindowName = "hann"): Spectrum | null {
  const samples: number[] = [];
  for (let i = 0; i < v.length; i++) {
    const x = v[i];
    if (x !== null && Number.isFinite(x)) samples.push(x);
  }
  const m = Math.min(samples.length, MAX_FFT_POINTS);
  if (m < 8 || !(dt > 0)) return null;
  const data = samples.slice(samples.length - m);
  const mean = data.reduce((a, b) => a + b, 0) / m;
  let n = 1;
  while (n < m) n <<= 1;
  const re = new Float64Array(n);
  const im = new Float64Array(n);
  const { w, gain } = windowCoefficients(windowName, m);
  for (let i = 0; i < m; i++) re[i] = (data[i] - mean) * w[i];
  fft(re, im);
  const bins = n / 2 + 1;
  const f = new Float64Array(bins);
  const amp = new Float64Array(bins);
  const df = 1 / (n * dt);
  for (let k = 0; k < bins; k++) {
    f[k] = k * df;
    const mag = Math.hypot(re[k], im[k]) / (m * gain);
    amp[k] = k === 0 || k === n / 2 ? mag : 2 * mag;
  }
  amp[0] = Math.abs(mean);
  return { f, amp, df, n };
}

export interface Harmonic {
  order: number;
  f: number;
  amp: number;
  /** Relative to the fundamental, in %. */
  percent: number;
}

const PEAK_SEARCH_BINS = 3;       // the window spreads a line over a few bins

function peakNear(s: Spectrum, f: number): { f: number; amp: number } {
  const k = Math.round(f / s.df);
  let best = -1, bestAmp = -1;
  for (let i = Math.max(1, k - PEAK_SEARCH_BINS); i <= Math.min(s.amp.length - 1, k + PEAK_SEARCH_BINS); i++) {
    if (s.amp[i] > bestAmp) {
      bestAmp = s.amp[i];
      best = i;
    }
  }
  return best < 0 ? { f, amp: 0 } : { f: s.f[best], amp: bestAmp };
}

/** Fundamental (largest peak above DC, or near `fundamental`), harmonics up to `maxOrder` and THD in %. */
export function harmonics(s: Spectrum, maxOrder = 40, fundamental?: number): { list: Harmonic[]; thd: number } {
  let f1: number;
  if (fundamental && fundamental > 0) f1 = peakNear(s, fundamental).f;
  else {
    let best = 1;
    for (let k = 2; k < s.amp.length; k++) if (s.amp[k] > s.amp[best]) best = k;
    f1 = s.f[best];
  }
  const fMax = s.f[s.f.length - 1];
  const a1 = peakNear(s, f1).amp;
  const list: Harmonic[] = [];
  let sum2 = 0;
  for (let h = 1; h <= maxOrder && h * f1 <= fMax; h++) {
    const p = peakNear(s, h * f1);
    list.push({ order: h, f: p.f, amp: p.amp, percent: a1 > 0 ? (100 * p.amp) / a1 : NaN });
    if (h > 1) sum2 += p.amp * p.amp;
  }
  return { list, thd: a1 > 0 ? (100 * Math.sqrt(sum2)) / a1 : NaN };
}

// ---------------------------------------------------------------------- step response

export interface StepResponse {
  initial: number;
  final: number;
  /** 10 % → 90 % of the step. */
  riseTime: number;
  /** Peak beyond the final value, in % of the step. */
  overshoot: number;
  /** Time from the start of the step until the signal stays within ±band % of the final value. */
  settlingTime: number;
  stepStart: number;
}

const EDGE_FRACTION = 0.1;        // the first and last 10 % of the range give the initial and final value

/** Step response in the range: initial and final values from its first and last 10 %. */
export function stepResponse(t: ArrayLike<number>, v: Values, bandPercent = 2): StepResponse | null {
  const idx: number[] = [];
  for (let i = 0; i < v.length; i++) if (v[i] !== null && Number.isFinite(v[i] as number)) idx.push(i);
  if (idx.length < 20) return null;
  const edge = Math.max(2, Math.floor(idx.length * EDGE_FRACTION));
  const avg = (list: number[]) => list.reduce((a, i) => a + (v[i] as number), 0) / list.length;
  const initial = avg(idx.slice(0, edge));
  const final = avg(idx.slice(idx.length - edge));
  const step = final - initial;
  if (!step) return null;
  const at = (fraction: number) => {
    const level = initial + fraction * step;
    const i = idx.find((k) => (step > 0 ? (v[k] as number) >= level : (v[k] as number) <= level));
    return i === undefined ? NaN : t[i];
  };
  const t10 = at(0.1), t90 = at(0.9), stepStart = at(0.02);
  let peak = initial;
  for (const i of idx) {
    const x = v[i] as number;
    if (step > 0 ? x > peak : x < peak) peak = x;
  }
  const band = (Math.abs(step) * bandPercent) / 100;
  let lastOut = -1;
  for (const i of idx) if (Math.abs((v[i] as number) - final) > band) lastOut = i;
  const settle = lastOut < 0 ? stepStart : t[Math.min(idx[idx.length - 1], lastOut + 1)];
  return {
    initial, final, stepStart, riseTime: t90 - t10,
    overshoot: Math.max(0, ((peak - final) / step) * 100),
    settlingTime: settle - stepStart,
  };
}

// ---------------------------------------------------------------------- math channels

export type MathOp = "sub" | "add" | "mul" | "div" | "mag" | "avg";

export const MATH_OPS: [MathOp, string][] = [
  ["sub", "A − B"], ["add", "A + B"], ["mul", "A · B (power)"], ["div", "A / B"],
  ["mag", "√(A² + B²) (magnitude)"], ["avg", "moving average of A"],
];

/** A computed trace from channels A and B (`n`: samples of the moving average). */
export function mathChannel(op: MathOp, a: Values, b: Values | null, n = 10): (number | null)[] {
  const out: (number | null)[] = new Array(a.length);
  if (op === "avg") {
    let sum = 0, count = 0;
    const win: number[] = [];
    for (let i = 0; i < a.length; i++) {
      const x = a[i];
      if (x !== null && Number.isFinite(x)) {
        win.push(x);
        sum += x;
        count++;
        if (win.length > n) {
          sum -= win.shift()!;
          count--;
        }
      }
      out[i] = count ? sum / count : null;
    }
    return out;
  }
  for (let i = 0; i < a.length; i++) {
    const x = a[i];
    const y = b ? b[i] : null;
    if (x === null || y === null || !Number.isFinite(x) || !Number.isFinite(y)) {
      out[i] = null;
      continue;
    }
    switch (op) {
      case "sub": out[i] = x - y; break;
      case "add": out[i] = x + y; break;
      case "mul": out[i] = x * y; break;
      case "div": out[i] = y === 0 ? null : x / y; break;
      case "mag": out[i] = Math.hypot(x, y); break;
    }
  }
  return out;
}

// ---------------------------------------------------------------------- formatting

/** Engineering format with SI prefix: 0.00123 -> "1.23 m", unit appended. */
export function eng(value: number, unit = "", digits = 4): string {
  if (!Number.isFinite(value)) return "–";
  if (value === 0) return `0${unit ? " " + unit : ""}`;
  const prefixes = ["p", "n", "µ", "m", "", "k", "M", "G"];
  let e = Math.floor(Math.log10(Math.abs(value)) / 3);
  e = Math.max(-4, Math.min(3, e));
  const scaled = value / 10 ** (3 * e);
  return `${+scaled.toPrecision(digits)} ${prefixes[e + 4]}${unit}`.trim();
}
