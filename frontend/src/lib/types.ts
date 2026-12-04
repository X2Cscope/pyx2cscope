// Shapes of the data the backend sends (see pyx2cscope/app/*.py).

export interface ConnectionParams {
  elf_file: string;
  interface: "serial" | "tcp" | "can";
  port: string;
  baud_rate: number;
  host: string;
  tcp_port: number;
  can_bustype: string;
  can_channel: string | number;
  can_baud_rate: number;
  can_id_tx: number;
  can_id_rx: number;
  can_mode: string;
}

export interface Status {
  connected: boolean;
  params: ConnectionParams;
  device_info: Record<string, string>;
  streaming: boolean;
  variables: number;
  sfrs: number;
  elf_changed: boolean;
  session_path: string | null;
  session_name: string;
  settings: Settings;
}

export interface Settings {
  update_frequency_hz: number;
}

export interface VariableDescription {
  name: string;
  sfr: boolean;
  type: string;
  address: number;
  byte_size: number;
  bit_size: number;
  bit_offset: number;
  array_size: number;
  signed: boolean;
  integer: boolean;
  enum: Record<string, number>;
  minimum: number | null;
  maximum: number | null;
  kind: "bool" | "enum" | "bits" | "int" | "float" | "array";
}

export interface WatchItem {
  name: string;
  sfr: boolean;
  live: boolean;
  scaling: number;
  offset: number;
  unit: string;
}

export interface WatchRow {
  name: string;
  sfr: boolean;
  raw: any;
  value: any;
  error: string | null;
}

export interface ScopeChannel {
  name: string;
  sfr: boolean;
  gain: number;
  offset: number;
  visible: boolean;
  /** CSS colour of the trace; empty uses the default colour of the channel slot. */
  color?: string;
}

export interface TriggerSettings {
  enabled: boolean;
  channel: string;
  level: number;
  edge: "rising" | "falling";
  delay: number;
}

export interface ScopeConfig {
  channels: ScopeChannel[];
  trigger: TriggerSettings;
  sample_time: number;
}

export interface ScopeState {
  state: "idle" | "single" | "continuous";
  config: ScopeConfig;
  captures: number;
  update_frequency_hz: number;
}

export interface ScopeCapture {
  time: number;
  dt: number;
  t0: number;
  samples: number;
  channels: Record<string, (number | null)[]>;
  triggered: boolean;
  capture: number;
}

export interface StreamState {
  running: boolean;
  channels: string[];
  sfr: boolean[];
  samples: number;
  lost: number;
  stop_reason: string | null;
  supported: boolean;
  stream_sample_time: number;
  auto_stream_sample_time: boolean;
  update_frequency_hz: number;
  rate: number;
  recorded: number;
}

export interface ScriptState {
  running: boolean;
  path: string | null;
  exit_code: number | null;
  session_script?: string;
}

export interface WidgetVar {
  name: string;
  sfr: boolean;
  label: string;
  color: string;
}

export interface Widget {
  id: string;
  /** Variable of single-variable widgets; empty for text, group, picture, scope and multi-variable widgets. */
  name: string;
  sfr: boolean;
  kind: string;
  label: string;
  unit: string;
  /** Grid cells (grid layout) or pixels (free layout). */
  x: number;
  y: number;
  w: number;
  h: number;
  minimum: number | null;
  maximum: number | null;
  step: number | null;
  ramp_rate: number;
  writable: boolean;
  /** Variables of multi-trend, X-Y plot and data logger. */
  vars: WidgetVar[];
  /** Settings of the widget type (see dashboard/registry.ts). */
  props: Record<string, any>;
}

export interface LoggerStatus {
  running: boolean;
  paused: boolean;
  path: string;
  samples: number;
  skipped: number;
  error: string;
  started: number | null;
}

export interface DashboardCanvas {
  width: number;
  height: number;
  snap: number;
}

export interface DashboardState {
  poll_s: number;
  layout: "grid" | "free";
  canvas: DashboardCanvas;
  widgets: Widget[];
  armed: boolean;
  changed: string[];
  ramping: string[];
  loggers: Record<string, LoggerStatus>;
}

export interface RecentSession {
  path: string;
  name: string;
  elf_file: string;
  interface: string;
  used_at: string;
  exists: boolean;
}

export interface SessionInfo {
  path: string | null;
  session: any;
  recent: RecentSession[];
}

export interface FileEntry {
  name: string;
  path: string;
  dir: boolean;
  size: number;
  mtime: number;
}

export interface RemoteStatus {
  enabled: boolean;
  port: number;
  running: boolean;
  error: string | null;
  password_set: boolean;
  main_is_external: boolean;
  urls: string[];
  local?: boolean;
}

export interface ProgramSettings {
  hex_file: string;
  device: string;
  tool: string;
  serial: string;
  supply_power: boolean;
  /** Volts (ipecmd only); 0 = default voltage of the device. */
  supply_voltage: number;
}

export interface ProgramState {
  running: boolean;
  ok: boolean | null;
  exit_code: number | null;
  backend: string;
  message: string;
  started: number | null;
  finished: number | null;
}

export interface ProgramInfo {
  settings: ProgramSettings;
  defaults: { hex_file: string; device: string; tool: string; source: string };
  effective: ProgramSettings;
  tools: { backend: "auto" | "mplab" | "ipecmd"; active: "mplab" | "ipecmd" | ""; mplab: string; ipecmd: string; mplab_configured: string;
    ipecmd_configured: string; available: boolean };
  state: ProgramState;
}

export interface ConnectedTool {
  name: string;
  id: string;
  serial: string;
}

export interface AppInfo {
  version: string;
  desktop: boolean;
  local: boolean;
  roots: string[];
  file_kinds: string[];
}
