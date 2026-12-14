import { call } from "./api";

/** Marketing/Comunicación and Dirección/PMO. Contract: backend/internal/api/bizwork.go (/api/v1). */

export interface ClaimSupport { kind?: string; title?: string; ref?: string; page?: string }
export interface Claim {
  id: string; office_id?: string; office_name?: string; text: string; type: string; product?: string; markets?: string[];
  support: ClaimSupport; valid_from?: string; valid_until?: string; status: "proposed" | "approved" | "withdrawn";
  comparative: boolean; approved_by?: string; legal_approved_by?: string;
}
export type Verdict = "supported" | "unsupported" | "expired" | "needs_legal" | "pending_approval" | "market_not_covered";
export interface Finding {
  sentence: string; type: string; verdict: Verdict; blocking: boolean; claim_id?: string; claim?: string; support?: ClaimSupport; valid_until?: string; reason: string;
}
export interface CheckResult { findings: Finding[]; checked: number; supported: number; blocking: number; needs_legal: boolean }
export interface VoiceCheck { rule: string; pass: boolean; penalty: number; detail: string; fix?: string }
export interface VoiceScore { score: number; checks: VoiceCheck[]; passed: boolean }
export interface ReviewResult { claims: CheckResult; voice?: VoiceScore }

export type EditorialStatus = "idea" | "borrador" | "revision" | "aprobado" | "publicado" | "retirado";
export interface EditorialItem {
  id: string; office_id?: string; title: string; channel: string; owner?: string; status: EditorialStatus; publish_at?: string; market?: string;
  campaign?: string; confirm_dates?: boolean; embargo: boolean; embargo_until?: string; recurrence?: { every: "weekly" | "monthly"; interval: number; until?: string };
}
export interface CalendarEntry { item: EditorialItem; date: string; key: string }

export interface CommentVerdict { text: string; category: string; escalate?: "legal" | "vocero"; reasons?: string[]; may_reply: boolean }
export interface CommentsReport { verdicts: CommentVerdict[]; counts: Record<string, number>; to_legal: number; to_spokesperson: number }

export interface Agreement {
  id: string; text: string; owner?: string; due?: string; due_note?: string; status: "open" | "done" | "dropped"; needs_owner: boolean; overdue?: boolean; meeting_title?: string; series_key: string;
}
export interface CaptureResult { created: Agreement[]; pending: Agreement[]; no_owner: Agreement[]; repeated: number }

export interface KeyResult {
  id: string; objective_id: string; title: string; metric: string; unit?: string; start: number; target: number; current: number;
  confidence?: "green" | "yellow" | "red"; progress: number; stale: boolean; value_hidden?: boolean; source: { kind: string; ref?: string; cell?: string };
}
export interface ObjectiveView { id: string; title: string; period: string; office_name?: string; progress: number; stale: number; at_risk: number; key_results: KeyResult[] }
export interface OkrOverview { objectives: ObjectiveView[]; stale: number; fresh: number; fresh_pct: number }

export interface StatusLine { project_id: string; name: string; light: "green" | "amber" | "red" | "done"; progress: number; changed: boolean; mismatch: boolean; no_update: boolean; risks: string[]; decisions: string[] }
export interface Portfolio { week: string; lines: StatusLine[]; counts: Record<string, number>; missing: string[]; decisions: string[]; mismatch_pct: number; on_time_pct: number }

export interface BoardPack { id: string; title: string; status: "draft_for_secretary" | "released" | "expired"; secretary: string; members: string[]; unsourced: number; version: number; no_transcript: boolean }

const id = (s: string) => encodeURIComponent(s);

export const bizworkApi = {
  claims: () => call<{ claims: Claim[] }>("GET", "/claims"),
  createClaim: (b: Partial<Claim> & { text: string }) => call<Claim>("POST", "/claims", b),
  approveClaim: (cid: string) => call<Claim>("POST", `/claims/${id(cid)}/approve`),
  review: (b: { text: string; office_id?: string; market?: string; channel?: string }) => call<ReviewResult>("POST", "/content/review", b),
  voiceTest: (b: { office_id?: string; channel: string; text: string }) => call<VoiceScore>("POST", "/brand-voice/test", b),
  calendar: (from: string, to: string, office?: string) => call<{ entries: CalendarEntry[] }>("GET", `/editorial?from=${from}&to=${to}${office ? `&office_id=${id(office)}` : ""}`),
  move: (iid: string, to: EditorialStatus, note = "") => call<EditorialItem>("POST", `/editorial/${id(iid)}/move`, { to, note }),
  preloadMarketDates: (office_id: string, country: string, year: number) => call<{ items: EditorialItem[] }>("POST", "/editorial/market-dates", { office_id, country, year }),
  classifyComments: (comments: string[]) => call<CommentsReport>("POST", "/comments/classify", { comments }),
  captureAgreements: (b: unknown) => call<CaptureResult>("POST", "/agreements/capture", b),
  pendingAgreements: (series?: string) => call<{ agreements: Agreement[] }>("GET", `/agreements/pending${series ? `?series=${id(series)}` : ""}`),
  okr: () => call<OkrOverview>("GET", "/okr"),
  checkin: (kr: string, b: { value?: number; confidence: string; comment?: string }) => call<{ key_result: KeyResult }>("POST", `/okr/key-results/${id(kr)}/checkin`, b),
  portfolio: () => call<Portfolio>("GET", "/portfolio"),
  boardPacks: () => call<{ packs: BoardPack[] }>("GET", "/board-packs"),
  releasePack: (pid: string) => call<BoardPack>("POST", `/board-packs/${id(pid)}/release`),
};
