import { ApiError, call } from "./api";
import { API_URL } from "./config";
import { authFetch } from "./session";

/** Marketing/Comunicación and Dirección/PMO. Contract: backend/internal/api/bizwork.go (/api/v1). */

export interface ClaimSupport { kind?: string; title?: string; ref?: string; page?: string }
export interface Claim {
  id: string; office_id?: string; office_name?: string; text: string; type: string; product?: string; markets?: string[];
  support: ClaimSupport; valid_from?: string; valid_until?: string; status: "proposed" | "approved" | "withdrawn";
  comparative: boolean; approved_by?: string; legal_approved_by?: string;
}
export interface ClaimInput { office_id?: string; text: string; type?: string; product?: string; markets?: string[]; support: ClaimSupport; valid_from?: string; valid_until?: string }
export type Verdict = "supported" | "unsupported" | "expired" | "needs_legal" | "pending_approval" | "market_not_covered";
export interface Finding {
  sentence: string; type: string; verdict: Verdict; blocking: boolean; claim_id?: string; claim?: string; support?: ClaimSupport; valid_until?: string; reason: string; reason_code?: string; reason_args?: string[];
}
export interface CheckResult { findings: Finding[]; checked: number; supported: number; blocking: number; needs_legal: boolean }
export interface VoiceCheck { rule: string; pass: boolean; penalty: number; detail: string; code?: string; args?: string[]; fix?: string }
export interface VoiceScore { score: number; checks: VoiceCheck[]; passed: boolean }
export interface ReviewResult { claims: CheckResult; voice?: VoiceScore }

export interface VoiceExample { text: string; why?: string; fix?: string }
export interface RequiredTerm { term: string; note?: string; channels?: string[] }
export interface ChannelTone { tone?: string; formality?: string; max_words?: number; allow_emoji: boolean; max_exclamations?: number }
export interface Voice {
  id: string; office_id?: string; version: number; traits?: string[]; good?: VoiceExample[]; bad?: VoiceExample[]; banned?: string[];
  required?: RequiredTerm[]; channels?: Record<string, ChannelTone>;
}
export interface VoiceInput { office_id?: string; traits: string[]; good: VoiceExample[]; bad: VoiceExample[]; banned: string[]; required: RequiredTerm[]; channels: Record<string, ChannelTone> }

export type EditorialStatus = "idea" | "borrador" | "revision" | "aprobado" | "publicado" | "retirado";
export interface Recurrence { every: "weekly" | "monthly"; interval: number; until?: string }
export interface EditorialItem {
  id: string; office_id?: string; title: string; channel: string; owner?: string; status: EditorialStatus; publish_at?: string; market?: string;
  campaign?: string; body?: string; confirm_dates?: boolean; embargo: boolean; embargo_until?: string; recurrence?: Recurrence; approvals?: { by: string; at: string }[];
}
export interface ItemInput { office_id?: string; title: string; channel: string; owner?: string; publish_at?: string; market?: string; campaign?: string; body?: string; recurrence?: Recurrence | null; embargo?: boolean; embargo_until?: string; ai_generated?: boolean }
export interface CalendarEntry { item: EditorialItem; date: string; key: string }

export interface AIEntry {
  id: string; office_id?: string; what: string; kind: string; agent_id?: string; markets?: string[]; channel?: string; generated_at: string;
  label_due: boolean; label_text?: string; label_applied: boolean; reviewed_by?: string; reviewed_at?: string;
}
export interface LabelPolicy { mode: "markets" | "always" | "never"; markets: string[]; text: Record<string, string> }

export interface CommentVerdict { text: string; category: string; escalate?: "legal" | "vocero"; reasons?: string[]; may_reply: boolean }
export interface CommentsReport { verdicts: CommentVerdict[]; counts: Record<string, number>; to_legal: number; to_spokesperson: number }

export interface Agreement {
  id: string; office_id?: string; series_key: string; meeting_title?: string; meeting_date?: string; text: string; owner?: string; owner_id?: string; due?: string; due_note?: string;
  status: "open" | "done" | "dropped"; needs_owner: boolean; overdue?: boolean;
}
export interface ActionItemIn { text: string; owner?: string; owner_id?: string; due?: string }
export interface CaptureInput { office_id?: string; meeting_id?: string; meeting_title: string; meeting_date: string; series_key?: string; items: ActionItemIn[] }
export interface CaptureResult { created: Agreement[]; pending: Agreement[]; no_owner: Agreement[]; repeated: number }
export interface Reminder { owner: string; owner_id?: string; overdue: Agreement[]; due_soon: Agreement[] }

export interface Source { kind: string; ref?: string; sheet?: string; cell?: string; query?: string }
export interface KeyResult {
  id: string; objective_id: string; title: string; metric: string; unit?: string; start: number; target: number; current: number;
  confidence?: "green" | "yellow" | "red"; progress: number; stale: boolean; value_hidden?: boolean; source: Source; last_checkin?: string; owner?: string;
}
export interface Objective { id: string; office_id?: string; parent_id?: string; title: string; period: string; owner?: string; status: "active" | "closed" }
export interface ObjectiveView extends Objective { office_name?: string; key_results: KeyResult[]; progress: number; stale: number; at_risk: number; score?: number }
export interface OkrOverview { objectives: ObjectiveView[]; stale: number; fresh: number; fresh_pct: number }
export interface KRInput { objective_id: string; title: string; metric: string; unit?: string; start: number; target: number; source: Source; owner?: string }
export interface Checkin { id: string; kr_id: string; value?: number; confidence: string; comment?: string; by: string; at: string }

export interface Declared { light: string; done?: string; next?: string; risks?: string[]; decisions?: string[] }
export interface StatusLine {
  project_id: string; name: string; office_id?: string; owner?: string; light: "green" | "amber" | "red" | "done"; why?: string[]; why_codes?: { code: string; args?: string[] }[]; progress: number; previous_light?: string;
  changed: boolean; declared?: Declared; mismatch: boolean; no_update: boolean; risks: string[]; decisions: string[];
}
export interface Portfolio { week: string; lines: StatusLine[]; counts: Record<string, number>; missing: string[]; decisions: string[]; decision_items?: { project: string; code?: string; args?: string[]; text?: string }[]; mismatch_pct: number; on_time_pct: number }

export interface FigureSource { title?: string; ref?: string; page?: string }
export interface Figure { text: string; source?: FigureSource; traceable: boolean }
export interface Section { title: string; body: string; sources?: FigureSource[] }
export interface BoardPack {
  id: string; title: string; meeting_date?: string; secretary: string; members: string[]; status: "draft_for_secretary" | "released" | "expired";
  sections: Section[]; one_pager?: { facts: Figure[]; risks: Figure[]; decisions: Figure[] }; unsourced: number; version: number; no_transcript: boolean; expires_at?: string;
}
export interface PackInput { title: string; meeting_date?: string; members: string[]; sections: Section[]; one_pager?: { facts: Figure[]; risks: Figure[]; decisions: Figure[] } | null }

export interface BudgetLine { category: string; concept: string; months: (number | null)[]; total?: number | null; note?: string }
export interface BudgetSheet { id: string; office_id: string; year: number; currency: string; lines: BudgetLine[]; declared_total?: number | null; submitted: boolean }
export interface BudgetIssue { line: number; kind: string }
export interface BudgetSaved { sheet: BudgetSheet; issues: BudgetIssue[]; total: number }
export interface Consolidated {
  year: number; by_office: Record<string, number>; by_category: Record<string, number>; by_month: number[]; total: number; missing: string[]; draft: string[];
  issues?: Record<string, BudgetIssue[]>; previous_year_total?: number; delta_pct?: number; sum_check_ok: boolean;
}

export interface PlanTask { key: string; name: string; level: number; start?: string; finish?: string; milestone?: boolean; percent: number; owner?: string }
export interface ImportedPlan { plan: { name: string; tasks: PlanTask[]; warnings: string[] }; progress: number; template?: { id: string; name: string } }

/** Sends a project plan (Excel, CSV or MS Project XML) as the raw body; it can also be saved as a project template. */
export async function importPlan(file: File, createTemplate: boolean): Promise<ImportedPlan> {
  const ext = file.name.toLowerCase().split(".").pop() ?? "";
  const format = ext === "xlsx" ? "xlsx" : ext === "xml" ? "xml" : "csv";
  const name = file.name.replace(/\.[^.]+$/, "");
  const res = await authFetch(`${API_URL}/plans/import?format=${format}&name=${encodeURIComponent(name)}${createTemplate ? "&create_template=1" : ""}`, { method: "POST", body: file, cache: "no-store" });
  if (!res.ok) throw new ApiError(`POST /plans/import -> ${res.status}`, res.status);
  return (await res.json()) as ImportedPlan;
}

const id = (s: string) => encodeURIComponent(s);
const q = (o: Record<string, string | undefined>) => {
  const p = Object.entries(o).filter(([, v]) => v).map(([k, v]) => `${k}=${id(v as string)}`);
  return p.length ? `?${p.join("&")}` : "";
};

export const bizworkApi = {
  claims: () => call<{ claims: Claim[] }>("GET", "/claims"),
  createClaim: (b: ClaimInput) => call<Claim>("POST", "/claims", b),
  approveClaim: (cid: string) => call<Claim>("POST", `/claims/${id(cid)}/approve`),
  withdrawClaim: (cid: string) => call<Claim>("POST", `/claims/${id(cid)}/withdraw`),
  review: (b: { text: string; office_id?: string; market?: string; channel?: string }) => call<ReviewResult>("POST", "/content/review", b),

  voice: (office?: string) => call<{ voice: Voice | null }>("GET", `/brand-voice${q({ office_id: office })}`),
  saveVoice: (b: VoiceInput) => call<Voice>("PUT", "/brand-voice", b),
  voiceHistory: (office?: string) => call<{ versions: Voice[] }>("GET", `/brand-voice/history${q({ office_id: office })}`),
  restoreVoice: (vid: string) => call<Voice>("POST", `/brand-voice/${id(vid)}/restore`),
  voiceTest: (b: { office_id?: string; channel: string; text: string }) => call<VoiceScore>("POST", "/brand-voice/test", b),

  calendar: (from: string, to: string, office?: string) => call<{ entries: CalendarEntry[] }>("GET", `/editorial${q({ from, to, office_id: office })}`),
  createItem: (b: ItemInput) => call<EditorialItem>("POST", "/editorial", b),
  updateItem: (iid: string, b: Partial<ItemInput>) => call<EditorialItem>("PATCH", `/editorial/${id(iid)}`, b),
  move: (iid: string, to: EditorialStatus, note = "") => call<EditorialItem>("POST", `/editorial/${id(iid)}/move`, { to, note }),
  liftEmbargo: (iid: string) => call<EditorialItem>("POST", `/editorial/${id(iid)}/lift-embargo`),
  confirmDates: (iid: string) => call<EditorialItem>("POST", `/editorial/${id(iid)}/confirm-dates`),
  preloadMarketDates: (office_id: string, country: string, year: number) => call<{ items: EditorialItem[] }>("POST", "/editorial/market-dates", { office_id, country, year }),

  aiRegister: () => call<{ entries: AIEntry[] }>("GET", "/ai-content"),
  aiPolicy: () => call<LabelPolicy>("GET", "/ai-content/policy"),
  saveAiPolicy: (p: LabelPolicy) => call<LabelPolicy>("PUT", "/ai-content/policy", p),
  reviewAi: (eid: string) => call<AIEntry>("POST", `/ai-content/${id(eid)}/review`),
  classifyComments: (text: string) => call<CommentsReport>("POST", "/comments/classify", { text }),

  capture: (b: CaptureInput) => call<CaptureResult>("POST", "/agreements/capture", b),
  pending: (office?: string) => call<{ agreements: Agreement[] }>("GET", `/agreements/pending${q({ office_id: office })}`),
  reminders: () => call<{ reminders: Reminder[] }>("GET", "/agreements/reminders"),
  updateAgreement: (aid: string, b: { owner?: string; owner_id?: string; due?: string; status?: string }) => call<Agreement>("PATCH", `/agreements/${id(aid)}`, b),

  okr: (office?: string) => call<OkrOverview>("GET", `/okr${q({ office_id: office })}`),
  createObjective: (b: { office_id?: string; parent_id?: string; title: string; period: string; owner?: string }) => call<Objective>("POST", "/okr/objectives", b),
  closeObjective: (oid: string) => call<Objective>("POST", `/okr/objectives/${id(oid)}/close`),
  createKR: (b: KRInput) => call<KeyResult>("POST", "/okr/key-results", b),
  checkin: (kr: string, b: { value?: number; confidence: string; comment?: string }) => call<{ checkin: Checkin; key_result: KeyResult }>("POST", `/okr/key-results/${id(kr)}/checkin`, b),
  krHistory: (kr: string) => call<{ checkins: Checkin[] }>("GET", `/okr/key-results/${id(kr)}/history`),

  portfolio: () => call<Portfolio>("GET", "/portfolio"),
  declare: (b: { project_id: string; light: string; done?: string; next?: string; risks?: string[]; decisions?: string[] }) => call<{ status: string; computed: string }>("POST", "/portfolio/declare", b),

  boardPacks: () => call<{ packs: BoardPack[]; draft_retention_days: number }>("GET", "/board-packs"),
  boardPack: (pid: string) => call<BoardPack>("GET", `/board-packs/${id(pid)}`),
  createPack: (b: PackInput) => call<BoardPack>("POST", "/board-packs", b),
  updatePack: (pid: string, b: PackInput) => call<BoardPack>("PATCH", `/board-packs/${id(pid)}`, b),
  releasePack: (pid: string) => call<BoardPack>("POST", `/board-packs/${id(pid)}/release`),
  revisePack: (pid: string) => call<BoardPack>("POST", `/board-packs/${id(pid)}/revise`),

  sheet: (office: string, year: number) => call<BudgetSaved>("GET", `/budget/${id(office)}/${year}`),
  consolidated: (year: number, expected: string[]) => call<Consolidated>("GET", `/budget/consolidated${q({ year: String(year), expected: expected.join(",") })}`),
  saveBudget: (office: string, year: number, b: { currency?: string; lines: BudgetLine[]; declared_total?: number | null }) => call<BudgetSaved>("PUT", `/budget/${id(office)}/${year}`, b),
  submitBudget: (office: string, year: number) => call<BudgetSheet>("POST", `/budget/${id(office)}/${year}/submit`),
};

/** The Excel template of the budget capture (the same for every department). */
export async function budgetTemplate(officeName: string, year: number): Promise<{ blob: Blob; name: string }> {
  const res = await authFetch(`${API_URL}/budget/template?year=${year}&office_name=${encodeURIComponent(officeName)}`, { cache: "no-store" });
  if (!res.ok) throw new ApiError(`GET /budget/template -> ${res.status}`, res.status);
  return { blob: await res.blob(), name: `presupuesto-${year}.xlsx` };
}
