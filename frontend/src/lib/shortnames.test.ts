import { describe, expect, it } from "vitest";
import { shortNames } from "./shortnames";

describe("shortNames", () => {
  it("keeps only the last part when it is unique", () => {
    expect(shortNames(["motor.apiData.velocityReference", "motor.idq.q"])).toEqual(["velocityReference", "q"]);
  });

  it("adds parts until the names differ", () => {
    expect(shortNames(["motor.idq.q", "motor.vdq.q", "motor.idq.d"])).toEqual(["idq.q", "vdq.q", "d"]);
  });

  it("handles array elements and plain names", () => {
    expect(shortNames(["buf[1]", "a.b[0].alpha", "c.b[1].alpha"])).toEqual(["buf[1]", "b[0].alpha", "b[1].alpha"]);
  });

  it("keeps identical names whole", () => {
    expect(shortNames(["x.y", "x.y"])).toEqual(["x.y", "x.y"]);
  });
});
