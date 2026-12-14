import { call, ApiError } from "./api";
import { API_URL } from "./config";
import { authFetch } from "./session";
import type { FormField, MyTask, Proposal, VoiceDecision } from "./automationLogic";

/** Contracts: backend/internal/api/my_tasks.go, extractions.go, voice.go and the /fill and /versions routes of request_library.go. */
const id = encodeURIComponent;

export interface OfficeChoice { id: string; name: string }
export interface TaskInput { title: string; instruction: string; cron: string; timezone: string; office_id: string; agent_id?: string; destination?: { kind: "chat" | "folder"; folder?: string }; enabled?: boolean }

export const myTasksApi = {
  propose: (text: string, timezone: string) => call<{ proposal: Proposal | null; offices?: OfficeChoice[] }>("POST", "/my-tasks/propose", { text, timezone }),
  mine: async (): Promise<MyTask[]> => { const r = await call<unknown>("GET", "/my-tasks"); return Array.isArray(r) ? (r as MyTask[]) : []; },
  ofOffice: async (office: string): Promise<MyTask[]> => { const r = await call<unknown>("GET", `/my-tasks?office=${id(office)}`); return Array.isArray(r) ? (r as MyTask[]) : []; },
  create: (b: TaskInput) => call<MyTask>("POST", "/my-tasks", b),
  update: (t: string, b: TaskInput) => call<MyTask>("PATCH", `/my-tasks/${id(t)}`, b),
  pause: (t: string) => call<MyTask>("POST", `/my-tasks/${id(t)}/pause`, {}),
  resume: (t: string) => call<MyTask>("POST", `/my-tasks/${id(t)}/resume`, {}),
  share: (t: string, users: string[]) => call<MyTask>("PUT", `/my-tasks/${id(t)}/share`, { users }),
  remove: (t: string) => call<unknown>("DELETE", `/my-tasks/${id(t)}`),
  runs: (t: string) => call<{ runs: { id: string; at: string; status: string; reason?: string }[] }>("GET", `/my-tasks/${id(t)}/runs`),
};

export interface FormVersion { version: number; title: string; text: string; schema: FormField[]; changed_by: string; changed_at: string }

export const formsApi = {
  fill: (item: string, answers: Record<string, string>) => call<{ text: string; agent_id: string; version: number }>("POST", `/request-library/${id(item)}/fill`, { answers }),
  versions: (item: string) => call<{ versions: FormVersion[]; current: number }>("GET", `/request-library/${id(item)}/versions`),
};

export interface ExField { key: string; label: string; type: string; required: boolean; hint?: string }
export interface Extraction { id: string; office_id: string; name: string; folder_path: string; fields: ExField[]; target: { xlsx_path?: string }; min_confidence: number; enabled: boolean; version: number }
export interface ExValue { key: string; value: string; confidence: number; page?: number; quote?: string; issue?: string }
export interface ExRun { id: string; path: string; status: string; reason?: string; values: ExValue[]; created_at: string; done_at?: string }
export interface ExInput { name: string; folder_path: string; fields: ExField[]; target?: { xlsx_path?: string }; min_confidence?: number; enabled?: boolean }

export const extractionsApi = {
  list: (office: string) => call<{ extractions: Extraction[] }>("GET", `/offices/${id(office)}/extractions`),
  create: (office: string, b: ExInput) => call<Extraction>("POST", `/offices/${id(office)}/extractions`, b),
  patch: (e: string, b: Partial<ExInput>) => call<Extraction>("PATCH", `/extractions/${id(e)}`, b),
  remove: (e: string) => call<unknown>("DELETE", `/extractions/${id(e)}`),
  runs: (e: string, status = "") => call<{ runs: ExRun[]; counts: Record<string, number> }>("GET", `/extractions/${id(e)}/runs${status ? `?status=${id(status)}` : ""}`),
  rows: (e: string) => call<{ fields: ExField[]; rows: { n: number; cells: Record<string, string> }[] }>("GET", `/extractions/${id(e)}/rows`),
  review: (e: string, run: string, approve: boolean, values: Record<string, string>) => call<ExRun>("POST", `/extractions/${id(e)}/runs/${id(run)}/review`, { approve, values }),
  retry: (e: string, run: string) => call<ExRun>("POST", `/extractions/${id(e)}/runs/${id(run)}/retry`, {}),
};

export const voiceApi = {
  policy: (office: string) => call<VoiceDecision>("GET", `/voice/policy?office=${id(office || "general")}`),
  /** The audio goes in the body and is never kept; the answer is the text only. */
  transcribe: async (audio: Blob, office: string, lang: string): Promise<string> => {
    const res = await authFetch(`${API_URL}/voice/transcribe?office=${id(office || "general")}&lang=${id(lang)}`, { method: "POST", headers: { "Content-Type": audio.type || "audio/webm" }, body: audio, cache: "no-store" });
    const text = await res.text();
    let body: { text?: string; code?: string } = {};
    try { body = JSON.parse(text); } catch { /* no JSON */ }
    if (!res.ok) throw new ApiError(`POST /voice/transcribe -> ${res.status}`, res.status, body.code, body);
    return body.text ?? "";
  },
};
