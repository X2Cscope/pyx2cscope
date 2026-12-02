import { describe, expect, it } from "vitest";
import { decodeStreamMessage, lowerBound, StreamBuffer, type StreamMessage } from "./streamdata";

function encode(seq: number, time: number[], channels: number[][], gaps: [number, number][] = []): ArrayBuffer {
  const n = time.length;
  const size = 24 + 8 * gaps.length + 8 * n * (1 + channels.length);
  const buffer = new ArrayBuffer(size);
  const view = new DataView(buffer);
  "XST1".split("").forEach((c, i) => view.setUint8(i, c.charCodeAt(0)));
  view.setUint32(4, seq, true);
  view.setUint32(8, n, true);
  view.setUint32(12, channels.length, true);
  view.setUint32(16, gaps.length, true);
  let pos = 24;
  for (const [index, lost] of gaps) {
    view.setUint32(pos, index, true);
    view.setUint32(pos + 4, lost, true);
    pos += 8;
  }
  for (const t of time) {
    view.setFloat64(pos, t, true);
    pos += 8;
  }
  for (const values of channels) {
    for (const v of values) {
      view.setFloat64(pos, v, true);
      pos += 8;
    }
  }
  return buffer;
}

function message(t0: number, n: number, dt = 0.001, gaps: [number, number][] = []): StreamMessage {
  const time = Array.from({ length: n }, (_, i) => t0 + i * dt);
  return decodeStreamMessage(encode(1, time, [time.map((t) => Math.sin(t * 50)), time.map((_, i) => i)], gaps))!;
}

describe("decodeStreamMessage", () => {
  it("decodes the binary layout of the backend", () => {
    const m = decodeStreamMessage(encode(7, [0, 0.5], [[1, 2], [3, 4]], [[1, 9]]))!;
    expect(m.seq).toBe(7);
    expect(Array.from(m.time)).toEqual([0, 0.5]);
    expect(m.channels.map((c) => Array.from(c))).toEqual([[1, 2], [3, 4]]);
    expect(m.gaps).toEqual([[1, 9]]);
  });

  it("rejects other data", () => {
    expect(decodeStreamMessage(new ArrayBuffer(30))).toBeNull();
  });
});

describe("StreamBuffer", () => {
  it("grows and keeps every sample in order", () => {
    const buffer = new StreamBuffer(["a", "b"], null);
    for (let k = 0; k < 50; k++) buffer.append(message(k * 2, 2000));
    expect(buffer.length).toBe(100_000);
    expect(buffer.tStart).toBe(0);
    expect(buffer.tEnd).toBeCloseTo(99.999, 6);
  });

  it("drops samples older than the limit", () => {
    const buffer = new StreamBuffer(["a", "b"], 1);
    buffer.append(message(0, 3000));
    expect(buffer.tEnd - buffer.tStart).toBeLessThanOrEqual(1.0000001);
  });

  it("reduces a long window to min/max pairs", () => {
    const buffer = new StreamBuffer(["a", "b"], null);
    buffer.append(message(0, 100_000));
    const w = buffer.window(0, 100, 1000);
    expect(w.x.length).toBeLessThanOrEqual(1002);
    expect(Math.max(...(w.y[0] as number[]))).toBeCloseTo(1, 2);
    expect(Math.min(...(w.y[0] as number[]))).toBeCloseTo(-1, 2);
    for (let i = 1; i < w.x.length; i++) expect(w.x[i]).toBeGreaterThanOrEqual(w.x[i - 1]);
  });

  it("breaks lines at gaps", () => {
    const buffer = new StreamBuffer(["a", "b"], null);
    buffer.append(message(0, 100, 0.001, [[50, 3]]));
    const w = buffer.window(0, 1, 1000);
    expect(w.y[0].filter((v) => v === null).length).toBe(1);
    expect(buffer.totalLost).toBe(3);
  });

  it("finds positions with lowerBound", () => {
    const t = new Float64Array([0, 1, 2, 3]);
    expect(lowerBound(t, 1.5, 0, 4)).toBe(2);
    expect(lowerBound(t, -1, 0, 4)).toBe(0);
    expect(lowerBound(t, 9, 0, 4)).toBe(4);
  });
});
