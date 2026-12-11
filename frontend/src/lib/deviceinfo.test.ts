import { describe, expect, it } from "vitest";
import { deviceInfoRows, formatBuildDate } from "./deviceinfo";

describe("formatBuildDate", () => {
  it("formats the library format", () => {
    expect(formatBuildDate("Mar 32019", "1220")).toBe("Mar 3 2019, 12:20");
    expect(formatBuildDate("Nov232023", "1500")).toBe("Nov 23 2023, 15:00");
  });

  it("reports a firmware without build date", () => {
    expect(formatBuildDate("---------", "----")).toBe("not set by the firmware");
    expect(formatBuildDate("", "")).toBe("not set by the firmware");
  });

  it("keeps unknown formats", () => {
    expect(formatBuildDate("2024-01-01", "12:00:00")).toBe("2024-01-01");
  });
});

describe("deviceInfoRows", () => {
  it("shows firmware and library build separately and keeps unknown fields", () => {
    const rows = deviceInfoRows({
      processor_id: "__GENERIC_MICROCHIP_PIC32__", uc_width: "32-bit", date: "Apr 12024", time: "0930",
      monitor_date: "Mar 32019", monitor_time: "1220", monitor_version: "5", AppVer: "1", dsp_state: "running", extra: "x",
    });
    expect(Object.fromEntries(rows)).toEqual({
      Processor: "__GENERIC_MICROCHIP_PIC32__", "Data width": "32-bit", State: "running", "Application version": "1",
      "Firmware built": "Apr 1 2024, 09:30", "X2Cscope library built": "Mar 3 2019, 12:20 (version 5)", extra: "x",
    });
  });
});
