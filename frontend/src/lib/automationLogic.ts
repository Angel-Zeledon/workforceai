// Pure logic of the personal automations: scheduled tasks («cada lunes a las 9...»), guided forms, watched-folder
// extractions and dictation. Contracts: backend/internal/mytasks, requestlib/forms.go, extractions, voice.

export interface When { kind: "hourly" | "daily" | "weekdays" | "weekly" | "monthly"; weekdays?: number[]; day?: number; hour: number; minute: number }

export interface Proposal { title: string; instruction: string; when: When; cron: string; timezone: string }

export interface MyTask {
  id: string; office_id: string; owner: string; title: string; instruction: string; agent_id: string; cron: string; timezone: string;
  destination: { kind: "chat" | "folder"; folder?: string }; enabled: boolean; paused_reason?: string; shared_with: string[];
  last_run_at?: string; next_at?: string; mine: boolean; leader: boolean;
}

const pad = (n: number) => String(n).padStart(2, "0");
export const timeText = (w: Pick<When, "hour" | "minute">): string => `${pad(w.hour)}:${pad(w.minute)}`;

/** The i18n key and variables that word a schedule: «Cada lunes a las 09:00». */
export function whenParts(w: When): { key: string; vars: Record<string, string | number> } {
  const time = timeText(w);
  switch (w.kind) {
    case "hourly": return { key: "auto.when.hourly", vars: { minute: pad(w.minute) } };
    case "weekdays": return { key: "auto.when.weekdays", vars: { time } };
    case "monthly": return { key: "auto.when.monthly", vars: { day: w.day ?? 1, time } };
    case "weekly": {
      const days = (w.weekdays ?? []).filter((d) => d >= 0 && d <= 6);
      return { key: days.length === 1 ? "auto.when.weekly1" : "auto.when.weeklyN", vars: { time, days: days.join(",") } };
    }
    default: return { key: "auto.when.daily", vars: { time } };
  }
}

/** i18n keys of the weekdays, 0 = Sunday. */
export const weekdayKey = (d: number): string => `auto.day.${d}`;

export type TaskState = "running" | "paused" | "stopped";
/** stopped = the system stopped it (its owner left); paused = somebody paused it. */
export function taskState(t: Pick<MyTask, "enabled" | "paused_reason">): TaskState {
  if (t.enabled) return "running";
  return t.paused_reason === "owner_left" ? "stopped" : "paused";
}

/** A task the person may still edit or resume. */
export const canEditTask = (t: Pick<MyTask, "mine" | "paused_reason">): boolean => t.mine && t.paused_reason !== "owner_left";

// ---- guided forms ----

export interface FormField {
  name: string; label: string; help?: string; type: "text" | "longtext" | "number" | "date" | "choice" | "person" | "file" | "department";
  required?: boolean; options?: string[]; min?: number; max?: number; max_len?: number; default?: string;
}

export const FIELD_TYPES = ["text", "longtext", "number", "date", "choice", "person", "file", "department"] as const;
export const FIELD_ERRORS = ["required", "too_long", "not_number", "too_small", "too_big", "not_date", "not_option", "unknown_person", "unknown_file", "unknown_department", "unknown_field"] as const;

/** The sentence of a field error (the server's code). */
export const fieldErrorKey = (code: string): string => ((FIELD_ERRORS as readonly string[]).includes(code) ? `auto.form.err.${code}` : "auto.form.err.invalid");

/** What the server said about each field, from the body of a refused fill. */
export function fieldErrorsOf(body: unknown): Record<string, { code: string; help?: string }> {
  const f = (body as { fields?: Record<string, { code?: unknown; help?: unknown }> } | null)?.fields;
  const out: Record<string, { code: string; help?: string }> = {};
  if (f && typeof f === "object") for (const [k, v] of Object.entries(f)) out[k] = { code: typeof v?.code === "string" ? v.code : "invalid", help: typeof v?.help === "string" ? v.help : undefined };
  return out;
}

/** The answers that are empty and required, so the button can wait; the server validates everything again. */
export function missingRequired(fields: FormField[], answers: Record<string, string>): string[] {
  return fields.filter((f) => f.required && !(answers[f.name] ?? f.default ?? "").trim()).map((f) => f.name);
}

export function emptyField(name: string): FormField { return { name, label: name, type: "text", required: true }; }

/** Keeps the schema in step with the blanks of the text: a field for every blank, none for a blank that is gone. */
export function syncFields(text: string, fields: FormField[]): FormField[] {
  const names: string[] = [];
  for (const m of text.matchAll(/\{\{([^{}\n]*?)\}\}/g)) { const n = m[1].trim(); if (n && !names.includes(n)) names.push(n); }
  return names.map((n) => fields.find((f) => f.name === n) ?? emptyField(n));
}

// ---- extractions ----

export const EXTRACTION_TYPES = ["text", "number", "money", "date", "taxid"] as const;
export const runStatusKey = (s: string): string => (["queued", "running", "ok", "review", "failed", "rejected"].includes(s) ? `auto.ex.status.${s}` : "auto.ex.status.unknown");
export const ISSUES = ["missing", "invalid", "low_confidence", "citation_not_found", "total_mismatch"] as const;
export const issueKey = (i: string): string => ((ISSUES as readonly string[]).includes(i) ? `auto.ex.issue.${i}` : "auto.ex.issue.unknown");
export const FAIL_REASONS = ["unreadable", "queue_full", "sheet_unavailable", "reader_failed", "data_policy", "extraction_gone"] as const;
export const failKey = (r?: string): string => (r && (FAIL_REASONS as readonly string[]).includes(r) ? `auto.ex.fail.${r}` : "auto.ex.fail.unknown");

/** A standard set of fields for an invoice: the usual case the screen offers first. */
export const INVOICE_FIELDS = [
  { key: "proveedor", label: "Proveedor", type: "text", required: true },
  { key: "rfc", label: "RFC", type: "taxid", required: true },
  { key: "fecha", label: "Fecha", type: "date", required: true },
  { key: "subtotal", label: "Subtotal", type: "money", required: false },
  { key: "iva", label: "IVA", type: "money", required: false },
  { key: "total", label: "Total", type: "money", required: true },
] as const;

// ---- dictation ----

export interface VoiceDecision { device: boolean; server: boolean; reason?: string }
export type DictationMode = "device" | "server" | "blocked";
export const VOICE_REASONS = ["no_provider", "zero_retention", "region", "policy_unavailable", "paused", "data_policy"] as const;
export const voiceReasonKey = (r?: string): string => (r && (VOICE_REASONS as readonly string[]).includes(r) ? `auto.voice.why.${r}` : "auto.voice.why.unknown");

/** Which way the microphone works: on the device when the browser can do it there (nothing leaves the computer), else
 * the platform's transcription when the department's data rules allow it, else not at all (and the button says why). */
export function chooseDictation(onDevice: boolean, d: VoiceDecision | null): DictationMode {
  if (onDevice) return "device";
  if (d?.server) return "server";
  return "blocked";
}

/** Asks the browser whether its speech recognition runs on this computer. Only a positive answer counts. */
export async function detectOnDevice(lang: string, win: unknown = typeof window === "undefined" ? undefined : window): Promise<boolean> {
  const w = win as { SpeechRecognition?: any; webkitSpeechRecognition?: any } | undefined;
  const SR = w?.SpeechRecognition ?? w?.webkitSpeechRecognition;
  if (!SR || typeof SR.available !== "function" || !("processLocally" in SR.prototype)) return false;
  try {
    const a = await SR.available({ langs: [lang], processLocally: true });
    return a === "available";
  } catch { return false; }
}

/** The recording format the browser can make (the platform accepts any audio/*). */
export function pickAudioMime(isSupported: (m: string) => boolean): string {
  for (const m of ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"]) if (isSupported(m)) return m;
  return "";
}

/** A cheap check before asking the server: does the sentence sound like something that repeats (es/en/pt)? The server
 *  decides for real; this only avoids a request for every message of the chat. */
export function looksRecurring(text: string): boolean {
  const s = text.toLowerCase();
  if (s.length < 8 || s.length > 600) return false;
  return /\b(cada|todos los|todas las|todos os|todas as|every|each (day|week|month)|daily|weekly|monthly|hourly|diariamente|semanalmente|mensualmente|toda semana|toda (segunda|terça|terca|quarta|quinta|sexta))\b/.test(s);
}
