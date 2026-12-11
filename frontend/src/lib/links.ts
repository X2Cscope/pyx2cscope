// Project links (documentation, GitHub, issues), opened in the system browser.
import { app } from "./state.svelte";

export const DOCS_URL = "https://x2cscope.github.io/pyx2cscope/";
export const SCRIPTING_DOCS_URL = "https://x2cscope.github.io/pyx2cscope/scripting.html";
export const REPO_URL = "https://github.com/X2Cscope/pyx2cscope";
export const ISSUES_URL = `${REPO_URL}/issues`;
export const RELEASES_URL = `${REPO_URL}/releases`;

/** URL of a new GitHub issue, with the version and the environment filled in. */
export function newIssueUrl(): string {
  const body = [
    "**What happened / what is missing**", "", "", "",
    "**Steps to reproduce**", "1. ", "", "",
    "**Environment**",
    `- pyX2Cscope: ${app.info?.version ?? "unknown"} (${app.info?.desktop ? "desktop window" : "browser"})`,
    `- System: ${navigator.userAgent}`,
    `- Connected: ${app.status?.connected ? `yes (${app.status.params.interface})` : "no"}`,
  ].join("\n");
  return `${ISSUES_URL}/new?${new URLSearchParams({ body })}`;
}

/** Open a web page: in the system browser from the desktop window, else in a new tab. */
export function openExternal(url: string) {
  const pywebview = (window as any).pywebview;
  if (pywebview?.api?.open_url) pywebview.api.open_url(url);
  else window.open(url, "_blank", "noopener");
}
