import { API_URL, MOCK } from "./config";
import { authFetch } from "./session";
import type {
  Agent, AgentDetail, Approval, ChatMessage, Counterargument, Conversation, Debate, Message, Metrics, Report, Request, StandingApproval, Task, ActivityItem,
} from "./types";
import type { AnswerKind, QuestionItem, SkipImpact } from "./questionsLogic";
import { afterRequest } from "./firstSteps";

/** A refused call. The message keeps the "METHOD path -> status" form other screens read; `code` is the backend's
 * stable error code when the body carries one (the drive's "not_found", "folder_invalid"...). */
export class ApiError extends Error {
  /** body: the parsed JSON of the error response, when there is one (a command's {status, error:{code,message}}). */
  constructor(message: string, public status: number, public code?: string, public body?: unknown) { super(message); }
}

export async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (MOCK) {
    const { mockBackend } = await import("./mock/engine");
    const out = (await mockBackend.handle(method, path, body)) as T;
    afterRequest(method, path);
    return out;
  }
  const res = await authFetch(`${API_URL}${path}`, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!res.ok) {
    let code: string | undefined;
    let parsed: unknown;
    try { parsed = JSON.parse(await res.text()); const j = parsed as { code?: unknown }; if (typeof j?.code === "string") code = j.code; } catch { /* no JSON body */ }
    throw new ApiError(`${method} ${path} -> ${res.status}`, res.status, code, parsed);
  }
  const text = await res.text();
  afterRequest(method, path);
  return (text ? JSON.parse(text) : {}) as T;
}
function list<T>(x: any): T[] {
  return Array.isArray(x) ? x : Array.isArray(x?.items) ? x.items : [];
}

/** Normalizes a history row from GET /conversations/{id}/messages (accepts `conversation` or `conversation_id`). */
export function toChatMessage(x: any, conv: string): ChatMessage {
  return {
    id: String(x.id ?? x.message_id ?? `${x.turn_id ?? "t"}:${x.from}:${x.ts}`),
    conversation: String(x.conversation ?? x.conversation_id ?? conv),
    turn_id: x.turn_id ?? null, from: String(x.from), to: String(x.to ?? ""),
    kind: x.kind ?? "chat", text: String(x.text ?? ""), reply_to: x.reply_to ?? null, ts: String(x.ts ?? new Date().toISOString()), handoff_to: x.handoff_to ?? null,
    ...(x.request_id ? { request_id: String(x.request_id) } : {}),
    ...(x.office_id ? { office_id: String(x.office_id) } : {}),
    ...(x.helper_group_id ? { helper_group_id: String(x.helper_group_id) } : {}),
    ...(Array.isArray(x.agent_ids) ? { agent_ids: x.agent_ids.map(String) } : {}),
    ...(x.author_id ? { author_id: String(x.author_id) } : {}),
    ...(x.author_name ? { author_name: String(x.author_name) } : {}),
    ...(x.model_provider ? { model_provider: String(x.model_provider) } : {}),
    ...(typeof x.model_local === "boolean" ? { model_local: x.model_local } : {}),
    ...(x.shared_legacy ? { shared_legacy: true } : {}),
    ...(Array.isArray(x.files) && x.files.length ? { files: x.files.filter((f: any) => f && typeof f.path === "string").map((f: any) => ({ file_id: f.file_id, path: f.path, name: String(f.name ?? f.path.split("/").pop()), mime: f.mime, size: f.size, version: f.version, action: f.action })) } : {}),
  };
}

/** GET /role-templates item (the fields the UI uses). Contract: backend/internal/api/roles.go. */
export interface RoleTemplate {
  id: string; version: number; category: string; risk_tier: string; seed: boolean;
  title: string; description: string; responsibilities: string[]; disclaimers: string[]; out_of_scope: string[];
  display: { color: string; appearance: { skin: string; hair: string; hair_style: string; accessory: string; tie: boolean; female: boolean } };
  tools: string[]; autonomy: { default: string; ceiling: string }; hired: number;
  /** what the role usually needs; never granted automatically */
  recommended_connections?: { provider: string; capabilities: string[]; why?: string }[];
}

export const api = {
  roleTemplates: async (locale: string) => list<RoleTemplate>(await call("GET", `/role-templates?locale=${encodeURIComponent(locale)}`)),
  hireFromTemplate: (template_id: string, locale: string, name?: string) =>
    call<{ agent: Agent; template_id: string }>("POST", "/agents/from-template", { template_id, locale, ...(name?.trim() ? { name: name.trim() } : {}) }),
  agents: async () => list<Agent>(await call("GET", "/agents")),
  agentDetail: (id: string) => call<AgentDetail>("GET", `/agents/${id}/detail`),
  tasks: async () => list<Task>(await call("GET", "/tasks")),
  requests: async () => list<Request>(await call("GET", "/requests")),
  conversations: async () => list<Conversation>(await call("GET", "/conversations")),
  messages: async (id: string) => list<Message>(await call("GET", `/conversations/${id}/messages`)),
  /** Chat history of "office" or "agent:<id>" (newest page; `before` is an ISO ts cursor). */
  chatHistory: async (conv: string, before?: string, limit = 60) => {
    const q = new URLSearchParams({ limit: String(limit), ...(before ? { before } : {}) });
    return list<any>(await call("GET", `/conversations/${conv}/messages?${q}`)).map((x) => toChatMessage(x, conv));
  },
  /** POST /messages: the backend decides who answers and replies over the WebSocket (chat.message / chat.typing / route.decided). */
  /** `customerId` (B12) scopes any request the turn creates to that customer (stored before the request exists). */
  /** `officeId` is the office the turn is for (the one in the header, or the one picked in "Para:"); absent = General. */
  /** `folder` (D2) is the department folder the turn works in (a /Offices/... folder the person can read; 400/404 otherwise). */
  postMessage: (conversation: string, text: string, attachments?: string[], customerId?: string, folder?: string, goalId?: string, helpers?: boolean, officeId?: string) =>
    call<{ message_id: string; turn_id: string }>("POST", "/messages", {
      conversation, text, ...(attachments?.length ? { attachments } : {}), ...(customerId ? { customer_id: customerId } : {}), ...(folder ? { folder } : {}), ...(goalId ? { goal_id: goalId } : {}), ...(helpers ? { helpers: true } : {}), ...(officeId ? { office_id: officeId } : {}),
    }),
  approvals: async () => list<Approval>(await call("GET", "/approvals")),
  reports: async () => list<Report>(await call("GET", "/reports")),
  report: (id: string) => call<Report>("GET", `/reports/${id}`),
  /** B7: the internal auditor's stamp of a request (raw; parse with parseRequestAudit). */
  requestAudit: (requestId: string) => call<unknown>("GET", `/requests/${encodeURIComponent(requestId)}/audit`),
  activity: async () => list<ActivityItem>(await call("GET", "/activity?limit=100")),
  metrics: () => call<Metrics>("GET", "/metrics"),
  postRequest: (text: string) => call<{ request_id: string }>("POST", "/requests", { text }),
  sendMessage: (convId: string, text: string) => call<unknown>("POST", `/conversations/${convId}/messages`, { text }),
  /** `always` (approve only) also stores a standing approval for this kind of action in the approval's project;
   * `scope` is "session" (about 8 hours) or "project" (the default when `always` is given). The server refuses
   * both unless the action is internal and reversible, and says so in `standing_error`. */
  decide: (id: string, decision: "approve" | "reject", note?: string, always?: { anyAgent: boolean; scope?: "session" | "project" }) =>
    call<{ standing?: StandingApproval; standing_error?: string }>("POST", `/approvals/${id}/decision`,
      always ? { decision, note, always_allow: true, always_allow_any_agent: always.anyAgent, scope: always.scope ?? "project" } : { decision, note }),
  /** Devil's advocate (B8): generates the advisory review of a high-risk approval on the first call and returns the cached one afterwards. */
  counterargument: (id: string, locale?: string) => call<Counterargument>("POST", `/approvals/${id}/counterargument`, locale ? { locale } : {}),
  /** Team debates (B5): newest first; advisory, the transcript is untrusted model output. */
  debates: async (requestId?: string) => list<Debate>(await call("GET", `/debates${requestId ? `?request_id=${encodeURIComponent(requestId)}` : ""}`)),
  debate: (id: string) => call<Debate>("GET", `/debates/${encodeURIComponent(id)}`),
  startDebate: (body: { topic: string; details?: string; options?: string[]; agent_ids?: string[]; locale?: string }) => call<Debate>("POST", "/debates", body),
  reset: () => call<unknown>("POST", "/demo/reset"),
  /** Needs your help: the questions agents asked people (open by default, newest first). */
  questions: async (status: "open" | "all" = "open") => list<QuestionItem>(await call("GET", `/questions?status=${status}`)),
  question: (id: string) => call<{ question: QuestionItem; impact?: SkipImpact; reassign_candidates?: { id: string; name: string; role: string; title: string }[] }>(
    "GET", `/questions/${encodeURIComponent(id)}`),
  /** Throws AnswerError: a refused or unconfirmed skip carries the server's impact analysis. */
  answerQuestion: (id: string, body: { kind: AnswerKind; text?: string; option?: string; file_path?: string; agent_id?: string; confirm?: boolean }) =>
    callWithBody<QuestionItem>("POST", `/questions/${encodeURIComponent(id)}/answer`, body),
  answerQuestions: (ids: string[], body: { kind: "text" | "option"; text?: string; option?: string }) =>
    call<{ answered: string[]; failed: Record<string, string> }>("POST", "/questions/answer-batch", { ids, ...body }),
};

/** An API error that kept its JSON body (code, impact...). */
export class AnswerError extends Error {
  status: number; code: string; impact?: SkipImpact;
  constructor(status: number, body: any) {
    super(String(body?.error || status));
    this.status = status; this.code = String(body?.code || ""); this.impact = body?.impact;
  }
}

async function callWithBody<T>(method: string, path: string, body: unknown): Promise<T> {
  if (MOCK) return call<T>(method, path, body);
  const res = await authFetch(`${API_URL}${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), cache: "no-store" });
  const text = await res.text();
  let data: any = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
  if (!res.ok) throw new AnswerError(res.status, data);
  afterRequest(method, path);
  return data as T;
}
