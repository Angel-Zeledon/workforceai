// Logic of «Revisiones de acceso». Pure functions: the server decides who may open, answer, re-assign, close or export;
// the screen only presents what it is given. Run the tests with: node --test src/lib/accessReviewLogic.test.mjs

export type ArKind = "member" | "agent" | "connector";
export type ArItemStatus = "pending" | "certified" | "revoked" | "expired";
export interface ArCampaign {
  id: string; name: string; scope_office: string; scope_label: string; kinds: ArKind[]; deadline: string;
  on_expire: "revoke" | "escalate"; escalation_days: number; repeat_days: number; status: "open" | "closed";
  created_at: string; closed_at?: string;
}
export interface ArProgress { total: number; pending: number; certified: number; revoked: number; expired: number; escalated: number; overdue: number }
export interface ArReviewerProgress extends ArProgress { reviewer_id: string; name: string }
export type ArDetail = ArCampaign & ArProgress & { reviewers: ArReviewerProgress[] };
export interface ArItem {
  id: string; campaign_id: string; kind: ArKind; office_id: string; office_label: string; subject_id: string; subject_label: string;
  agent_label?: string; detail: string; reviewer_id: string; first_reviewer: string; level: number; due_at: string; status: ArItemStatus;
  decided_by?: string; decided_at?: string; comment?: string; auto: boolean; escalations: number;
}
export interface ArMine { campaign: ArCampaign; items: ArItem[] }
export interface ArList { campaigns: (ArCampaign | ArDetail)[]; can_manage: boolean; can_export: boolean }

export const KINDS: ArKind[] = ["member", "agent", "connector"];

/** The share of lines with an answer, 0..100 (a campaign with no lines is done). */
export function percentDone(p: Pick<ArProgress, "total" | "pending">): number {
  if (p.total <= 0) return 100;
  return Math.round(((p.total - p.pending) / p.total) * 100);
}

/** Whether a line is late (pending and past its due date). */
export function isLate(it: Pick<ArItem, "status" | "due_at">, now: number): boolean {
  return it.status === "pending" && Date.parse(it.due_at) < now;
}

/** Whole days left until a date (negative once passed), counted in UTC days. */
export function daysLeft(iso: string, now: number): number {
  return Math.ceil((Date.parse(iso) - now) / 86_400_000);
}

/** The lines that still wait for an answer, soonest first. */
export function pendingSorted(items: ArItem[]): ArItem[] {
  return items.filter((i) => i.status === "pending").sort((a, b) => Date.parse(a.due_at) - Date.parse(b.due_at));
}

/** How many lines wait for the person across all campaigns. */
export function waitingCount(mine: ArMine[]): number {
  return mine.reduce((n, m) => n + m.items.filter((i) => i.status === "pending").length, 0);
}

/** What the form sends: a date as YYYY-MM-DD, a positive count of days or 0. */
export interface ArForm { name: string; scope_office: string; kinds: ArKind[]; deadline: string; on_expire: "revoke" | "escalate"; escalation_days: string; repeat_days: string }
export const EMPTY_FORM: ArForm = { name: "", scope_office: "", kinds: [...KINDS], deadline: "", on_expire: "escalate", escalation_days: "7", repeat_days: "0" };

/** The first problem of the form, or "" when it can be sent. `today` is YYYY-MM-DD. */
export function formError(f: ArForm, today: string): "" | "name" | "kinds" | "deadline" | "days" {
  if (f.name.trim() === "" || f.name.trim().length > 120) return "name";
  if (f.kinds.length === 0) return "kinds";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(f.deadline) || f.deadline <= today) return "deadline";
  const e = Number(f.escalation_days), r = Number(f.repeat_days);
  if (!Number.isInteger(e) || e < 0 || e > 90 || !Number.isInteger(r) || r < 0 || r > 366) return "days";
  return "";
}

export function formBody(f: ArForm) {
  return {
    name: f.name.trim(), scope_office: f.scope_office, kinds: f.kinds, deadline: f.deadline, on_expire: f.on_expire,
    escalation_days: Number(f.escalation_days) || 0, repeat_days: Number(f.repeat_days) || 0,
  };
}

/** Adds or removes one kind, keeping the order of KINDS. */
export function toggleKind(kinds: ArKind[], k: ArKind): ArKind[] {
  const set = new Set(kinds);
  if (set.has(k)) set.delete(k);
  else set.add(k);
  return KINDS.filter((x) => set.has(x));
}

/** The key of what a line grants, in words: the role, the share level, or "" for a connector (only its name is shown). */
export function detailKey(kind: ArKind, detail: string): string {
  if (kind === "member") return detail === "lead" ? "ar.detail.lead" : "ar.detail.member";
  if (kind === "agent") return detail === "edit" ? "ar.detail.edit" : "ar.detail.chat";
  return "";
}

/** The name of the connector in a connector line («Nombre · capacidades»): only the name is shown. */
export function connectorName(detail: string): string {
  return detail.split(" · ")[0]?.trim() ?? "";
}

/** The key of the sentence for an error code the server answers (anything else: undefined, the generic note shows). */
export function arErrorKey(code: string | undefined): string | undefined {
  if (code === "already_decided") return "ar.err.decided";
  if (code === "invalid") return "ar.err.invalid";
  return undefined;
}
