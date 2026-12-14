// Choosing files: native dialog in the desktop window, built-in browser of the server's shared folders
// otherwise (the FileBrowser component shows `fileDialog`).

import { api, errorText } from "./api";
import { app, toast } from "./state.svelte";

export type FileKind = "elf" | "session" | "script" | "csv" | "matlab" | "dashboard" | "hex" | "program" | "any";

export const fileDialog = $state({
  open: false,
  mode: "open" as "open" | "save",
  kind: "any" as FileKind,
  title: "",
  filename: "",
  directory: "",
  resolve: null as ((path: string | null) => void) | null,
});

export async function pickFile(mode: "open" | "save", kind: FileKind, options: { title?: string; filename?: string; directory?: string } = {}): Promise<string | null> {
  if (app.info?.desktop) {
    try {
      // the window's own dialog keeps this window in front (the dashboard window would fall behind the
      // main window with the dialog of the server, which belongs to the main window)
      const own = (window as any).pywebview?.api?.choose_file;
      if (own) return (await own(mode, kind, options.directory ?? null, options.filename ?? null)) ?? null;
      const result = await api.post<{ path: string | null }>("/api/files/dialog", {
        mode, kind, directory: options.directory ?? null, filename: options.filename ?? null,
      });
      return result.path;
    } catch (error) {
      toast(errorText(error), "error");
      return null;
    }
  }
  return new Promise((resolve) => {
    fileDialog.mode = mode;
    fileDialog.kind = kind;
    fileDialog.title = options.title ?? (mode === "open" ? "Open file" : "Save file");
    fileDialog.filename = options.filename ?? "";
    fileDialog.directory = options.directory ?? "";
    fileDialog.resolve = resolve;
    fileDialog.open = true;
  });
}

/** A folder of this computer, with the native dialog of the desktop window; null without one or if cancelled. */
export async function pickFolder(directory = ""): Promise<string | null> {
  if (!app.info?.desktop) return null;
  try {
    const own = (window as any).pywebview?.api?.choose_file;
    if (own) return (await own("folder", "any", directory || null, null)) ?? null;
    const result = await api.post<{ path: string | null }>("/api/files/dialog", {
      mode: "folder", kind: "any", directory: directory || null, filename: null,
    });
    return result.path;
  } catch (error) {
    toast(errorText(error), "error");
    return null;
  }
}

export function closeFileDialog(path: string | null) {
  const resolve = fileDialog.resolve;
  fileDialog.open = false;
  fileDialog.resolve = null;
  resolve?.(path);
}

export function dirname(path: string): string {
  const index = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  return index > 0 ? path.slice(0, index) : "";
}

export function basename(path: string): string {
  const index = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  return index >= 0 ? path.slice(index + 1) : path;
}

export function joinPath(folder: string, name: string): string {
  if (!folder) return name;
  const sep = folder.includes("\\") && !folder.includes("/") ? "\\" : "/";
  return folder.endsWith("/") || folder.endsWith("\\") ? folder + name : folder + sep + name;
}
