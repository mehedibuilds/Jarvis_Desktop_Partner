export type NodeId = "reflex" | "plan" | "gate" | "approve" | "execute";
export type Mode = "reflex" | "fast" | "careful" | "deep";
export type Conn = "connecting" | "online" | "offline" | "auth-failed" | "forbidden";
export type VoiceState = "off" | "idle" | "listening" | "transcribing" | "thinking" | "speaking";
export type CallStatus = "pending" | "waiting" | "ok" | "failed" | "blocked" | "declined";

export interface Ev {
  id: number;
  ts: number;
  type: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  data: any;
}

export interface Call {
  id: string;
  turn: number;
  tool: string;
  args: Record<string, unknown>;
  tier: number;
  needs: "none" | "tap" | "fingerprint";
  reason: string;
  status: CallStatus;
  message?: string;
  ms?: number;
  at: number;
}

export interface Stats {
  cpu: number; ram: number; ram_used_gb: number; ram_total_gb: number;
  disk?: number; disk_used_gb?: number; disk_total_gb?: number;
  gpu?: number | null; gpu_name?: string; gpu_mem_used_gb?: number; gpu_mem_total_gb?: number;
}

export interface AgentState { state: "working" | "idle"; task?: string; at: number }

export interface Turn {
  n: number;
  text: string;
  mode?: Mode;
  reply?: string;
  done: boolean;
  at: number;
}

export interface ApprovalItem {
  index: number;
  tool: string;
  args: Record<string, unknown>;
  needs: "tap" | "fingerprint";
  reason: string;
}

export interface Approval {
  id: string;
  turn: number;
  items: ApprovalItem[];
  expiresAt: number; // seconds since epoch
}

export interface Hello {
  version: string;
  session_id: string;
  roles: string[];
  active?: string[];            // providers that currently have a working key + model
  tools: string[];
  dry_run: boolean;
  scope?: "local" | "remote";
  user?: string;
}

export interface KeyEntry { id: string; label: string; last4: string; added: number }
export interface ProviderInfo { label: string; needs_key: boolean; keys: KeyEntry[]; configured: boolean }
export interface Slot { name: string; provider: string; roles: string[]; value: string }
export interface VoiceSettings {
  stt_language: string; stt_first: string; groq_stt_model: string; gemini_stt_model: string;
  gemini_tts_model: string; tts_voice: string; edge_backup: boolean; edge_first: boolean; edge_voice: string;
  edge_voice_en: string; speech_lang: string; address: string; greeting: boolean; wake: boolean; wake_window: number;
}
export interface MemoryItem { id: number; text: string; kind: string }
export interface VoiceTest { ok: boolean; message: string; pcm?: string; rate?: number }
export interface SettingsState {
  voice?: VoiceSettings;
  providers: Record<string, ProviderInfo>;
  slots: Slot[];
  secure_store: boolean;
  store_kind: string;
  sara?: { configured: boolean; url: string; last4: string };
  dry_run: boolean;
  roles: string[];
  active: string[];
}
export interface Account {
  name: string; label: string; installed: boolean; version: string;
  signed_in: boolean | null; install: string;
}
export interface TestResult { ok: boolean; message: string }
export interface ModelList { ok: boolean; models: string[]; message: string }

export interface State {
  conn: Conn;
  hello?: Hello;
  turns: Turn[];
  calls: Call[];
  notices: { at: number; text: string }[];
  active?: NodeId;
  visited: NodeId[];
  llm?: { role: string; model: string; provider: string };
  llmSeq: number;
  llmUsed: Record<string, string>;
  llmCount: Record<string, number>;
  approval?: Approval;
  voice: { enabled: boolean; state: VoiceState; available: boolean };
  stats?: Stats;
  /** Which specialist agents are working right now. Empty until a backend reports them. */
  agents: Record<string, AgentState>;
  /** All requests this session, even after the list below is trimmed. */
  turnCount: number;
  busy: boolean;
  lastId: number;
  settings?: SettingsState;
  memory?: { items: MemoryItem[]; count: number; search: string };
  accounts?: Account[];
  tests: Record<string, TestResult>;
  modelLists: Record<string, ModelList>;
  heard?: { text: string; noise: boolean; ignored?: boolean; at: number };
  voiceTest?: VoiceTest;
  settingsMsg?: { kind: "error" | "notice"; text: string; at: number };
}

export type Action =
  | { kind: "event"; ev: Ev }
  | { kind: "conn"; conn: Conn }
  | { kind: "reset" };
