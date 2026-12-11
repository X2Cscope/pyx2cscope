import { describe, expect, it } from "vitest";
import { eng, harmonics, mathChannel, measure, spectrum, stepResponse } from "./analysis";

const FS = 20_000;
const DT = 1 / FS;
const N = 8192;

function signal(fn: (t: number) => number, n = N): { t: number[]; v: number[] } {
  const t = Array.from({ length: n }, (_, i) => i * DT);
  return { t, v: t.map(fn) };
}

describe("measure", () => {
  it("sine: rms, mean, frequency", () => {
    const { t, v } = signal((x) => 2 + 3 * Math.sin(2 * Math.PI * 50 * x));
    const m = measure(t, v);
    expect(m.mean).toBeCloseTo(2, 1);
    expect(m.acRms).toBeCloseTo(3 / Math.SQRT2, 1);
    expect(m.pp).toBeCloseTo(6, 2);
    expect(m.frequency).toBeCloseTo(50, 0);
  });

  it("square wave: duty cycle", () => {
    const period = 1 / 100;
    const { t, v } = signal((x) => ((x % period) < 0.3 * period ? 1 : 0));
    expect(measure(t, v).duty).toBeCloseTo(0.3, 1);
  });

  it("skips null values", () => {
    expect(measure([0, 1, 2], [1, null, 3]).mean).toBe(2);
  });
});

describe("spectrum and harmonics", () => {
  it("finds the fundamental, amplitude and THD", () => {
    const { v } = signal((x) => 10 * Math.sin(2 * Math.PI * 1000 * x) + 1 * Math.sin(2 * Math.PI * 3000 * x));
    const s = spectrum(v, DT, "flattop")!;
    const h = harmonics(s, 10);
    expect(h.list[0].f).toBeCloseTo(1000, -1);
    expect(h.list[0].amp).toBeCloseTo(10, 0);
    expect(h.list[2].amp).toBeCloseTo(1, 0);
    expect(h.thd).toBeCloseTo(10, 0);
  });

  it("is null for too little data", () => {
    expect(spectrum([1, 2, 3], DT)).toBeNull();
  });
});

describe("stepResponse", () => {
  it("first-order step: rise time 2.2 tau, no overshoot", () => {
    const tau = 0.01;
    const { t, v } = signal((x) => (x < 0.05 ? 0 : 1 - Math.exp(-(x - 0.05) / tau)), 6000);
    const r = stepResponse(t, v)!;
    expect(r.final).toBeCloseTo(1, 1);
    expect(r.riseTime).toBeCloseTo(2.197 * tau, 2);
    expect(r.overshoot).toBeLessThan(1);
  });

  it("underdamped step: overshoot", () => {
    const { t, v } = signal((x) => (x < 0.02 ? 0 : 1 - Math.exp(-(x - 0.02) * 60) * Math.cos(2 * Math.PI * 40 * (x - 0.02))), 8000);
    expect(stepResponse(t, v)!.overshoot).toBeGreaterThan(20);
  });
});

describe("mathChannel and eng", () => {
  it("computes the operations", () => {
    expect(mathChannel("sub", [3, 5], [1, 1])).toEqual([2, 4]);
    expect(mathChannel("mag", [3], [4])).toEqual([5]);
    expect(mathChannel("div", [1], [0])).toEqual([null]);
    expect(mathChannel("avg", [1, 2, 3, 4], null, 2)).toEqual([1, 1.5, 2.5, 3.5]);
  });

  it("formats with SI prefixes", () => {
    expect(eng(0.00123, "s")).toBe("1.23 ms");
    expect(eng(1500, "Hz")).toBe("1.5 kHz");
    expect(eng(NaN)).toBe("–");
  });
});
