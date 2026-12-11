import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, errorText: String }));
vi.mock("./events", () => ({ EventSocket: class { on() {} onBinary() {} connect() {} } }));

const { formatDecimals } = await import("./state.svelte");

describe("formatDecimals (watch values)", () => {
  it("keeps values with up to 4 decimals as they are", () => {
    expect(formatDecimals(1.25)).toBe("1.25");
    expect(formatDecimals(3.1)).toBe("3.1");
    expect(formatDecimals(0.1234)).toBe("0.1234");
    expect(formatDecimals(42)).toBe("42");
  });

  it("removes binary noise of float32 and scaling", () => {
    expect(formatDecimals(Math.fround(1.37))).toBe("1.37");      // 1.3700000047683716
    expect(formatDecimals(123 * 0.01)).toBe("1.23");             // 1.2300000000000002
  });

  it("rounds only values with more than 4 decimals", () => {
    expect(formatDecimals(1.23456789)).toBe("1.2346");
    expect(formatDecimals(-12.345678)).toBe("-12.3457");
  });

  it("keeps small values readable", () => {
    expect(formatDecimals(-0.000012345)).toBe("-0.00001234");
  });
});
