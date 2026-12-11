// Readable rows of the target information (X2CScope.get_device_info()) for the Connect view.

const MONTH_DAY_YEAR = /^([A-Z][a-z]{2})([ \d]\d)(\d{4})$/;   // "Mar 32019", "Nov232023"
const HOUR_MINUTE = /^(\d{2})(\d{2})$/;                        // "1220"
const UNSET = /^-+$/;

/** Date and time as sent by the X2Cscope library ("Mar 32019" + "1220" -> "Mar 3 2019, 12:20"). */
export function formatBuildDate(date: unknown, time: unknown): string {
  const d = String(date ?? "").trim();
  const t = String(time ?? "").trim();
  if (!d || UNSET.test(d)) return "not set by the firmware";
  const md = MONTH_DAY_YEAR.exec(d);
  if (!md) return d;
  const mt = HOUR_MINUTE.exec(t);
  return `${md[1]} ${md[2].trim()} ${md[3]}${mt ? `, ${mt[1]}:${mt[2]}` : ""}`;
}

const KNOWN: [string, string][] = [
  ["processor_id", "Processor"],
  ["uc_width", "Data width"],
  ["dsp_state", "State"],
  ["AppVer", "Application version"],
];
const DATE_KEYS = ["date", "time", "monitor_date", "monitor_time", "monitor_version"];

/** Label/value rows: firmware build, X2Cscope library build, then the other fields (unknown ones as they are). */
export function deviceInfoRows(info: Record<string, unknown>): [string, string][] {
  const rows: [string, string][] = [];
  for (const [key, label] of KNOWN) if (key in info) rows.push([label, String(info[key])]);
  if ("date" in info) rows.push(["Firmware built", formatBuildDate(info.date, info.time)]);
  if ("monitor_date" in info) {
    const version = info.monitor_version !== undefined ? ` (version ${info.monitor_version})` : "";
    rows.push(["X2Cscope library built", formatBuildDate(info.monitor_date, info.monitor_time) + version]);
  }
  const shown = new Set([...KNOWN.map(([k]) => k), ...DATE_KEYS]);
  for (const [key, value] of Object.entries(info)) if (!shown.has(key)) rows.push([key, String(value)]);
  return rows;
}
