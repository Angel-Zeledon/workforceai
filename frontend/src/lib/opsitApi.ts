import { API_URL } from "./config";
import { ApiError, call } from "./api";
import { authFetch } from "./session";
import type { Finding, SlaView } from "./opsitLogic";

/** Operations and IT. Contract: backend/internal/api/opsit.go (rules in backend/internal/opsit). */

export interface CellFlag { row: number; col: number; code: string }
export interface MaintNotice { equipment: string; location: string; symptom: string; priority: string; safety: boolean; questions: string[] }
export interface Capture {
  id: string; dept: string; kind: string; status: string; header: string[]; rows: string[][]; flags: CellFlag[]; lines?: string[]; warnings?: string[];
  notice?: MaintNotice; edited?: boolean; created_at: string;
}
export interface DiffLine { item: string; zone?: string; system: number; counted: number; diff: number; pct: number; outside: boolean }
export interface Reconciliation { lines: DiffLine[]; compared: number; outside: number; accuracy: number; anomalies: string[]; skipped: string[]; note?: string }
export interface Pattern { kind: string; value: string; rate: number; base: number; lines: number }

export interface Label { es: string; en: string; pt: string }
export interface FieldDef { key: string; type: string; required?: boolean; options?: string[]; label: Label }
export interface FormDef { id: string; title: Label; intro: Label; fields: FieldDef[]; table?: FieldDef[]; notice?: string }
export interface FormRun { id: string; form: string; dept: string; values: Record<string, string>; rows?: string[][]; findings: Finding[]; status: string; updated_at: string }

export interface Step { n: number; section?: string; text: string; owner?: string; check?: string; safety?: boolean }
export interface Sop { id: string; dept: string; title: string; layout: string; steps: Step[]; version: number; status: string; owner_id?: string; review_by?: string; has_safety?: boolean; validity?: string; owner_name?: string }
export interface RunStep { n: number; done: boolean; na?: boolean; note?: string }
export interface SopRun { id: string; sop_id: string; title: string; steps: RunStep[]; status: string }
export interface ValidityRow { key: string; name: string; dept: string; owner_id: string; owner_name?: string; review_by: string; state: string; version?: number }

export interface Note { by: string; text: string; internal?: boolean; at: string }
export interface Ticket {
  id: string; requester: string; requester_name: string; title: string; description: string; priority: string; status: string; assignee?: string; notes: Note[];
  created_at: string; itsm_ref?: string; sla: SlaView; mine: boolean; working: boolean;
}

export interface TemplateItem { system: string; level?: string; critical?: boolean; max_days?: number; conflicts_with?: string[] }
export interface Template { scope: string; key: string; label: string; version: number; items: TemplateItem[] }
export interface AccessItem { system: string; level?: string; action: string; source?: string; critical?: boolean; done?: boolean; skipped?: boolean; evidence?: string; warnings?: string[]; max_days?: number }
export interface AccessRequest {
  id: string; kind: string; subject_id: string; subject_name: string; status: string; items: AccessItem[]; approvals: { by: string; role: string; at: string; note?: string }[];
  created_at: string; due_at?: string; note?: string;
}
export interface Ghost { subject_id: string; name: string; grants: { system: string; level?: string }[] }
export interface Drift { subject_id: string; system: string; removed: boolean }

export interface ChangeWindow { id: string; kind: string; title: string; start: string; end: string }
export interface Completeness { missing: string[]; problems: string[]; ready: boolean }
export interface Rfc { id: string; title: string; type: string; risk: string; status: string; description: string; reason: string; systems: string[]; plan: string; rollback: string; tests: string; comms: string; start?: string; end?: string; emergency_reason?: string; approvals: { by: string }[]; completeness: Completeness }

export interface Handoff { id: string; profile: string; title: string; description: string; priority: string; status: string; itsm_ref?: string; send_reason?: string; sent_by?: string; call?: { tool: string; arguments: Record<string, unknown>; requires_approval: boolean } }

export interface Metric { key: string; value: number; unit: string; baseline: number; good?: string }
export interface MetricsView { area: string; days: number; items: Metric[]; baseline_at: string }
export interface Inventory {
  no_owner: unknown[]; owner_left: unknown[]; owner_unknown: unknown[]; warranty_ending: unknown[]; unused_licenses: { product: string; idle: number }[]; licenses_ending: unknown[]; wasted_by_currency: Record<string, number>;
}
export interface ImportResult { created: number; updated: number; skipped: number; errors?: string[] }

async function form<T>(path: string, fd: FormData): Promise<T> {
  const res = await authFetch(`${API_URL}${path}`, { method: "POST", body: fd, cache: "no-store" });
  const text = await res.text();
  if (!res.ok) {
    let code: string | undefined;
    try { const j = JSON.parse(text) as { code?: unknown }; if (typeof j.code === "string") code = j.code; } catch { /* no body */ }
    throw new ApiError(`POST ${path} -> ${res.status}`, res.status, code);
  }
  return (text ? JSON.parse(text) : {}) as T;
}

const q = (o: Record<string, string | number | undefined>) => {
  const p = Object.entries(o).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");
  return p ? `?${p}` : "";
};
const e = encodeURIComponent;

export const opsitApi = {
  forms: () => call<{ forms: FormDef[] }>("GET", "/opsit/forms"),
  formCheck: (f: { form: string; values: Record<string, string>; rows?: string[][] }) => call<{ findings: Finding[] }>("POST", "/opsit/forms/check", f),
  formRuns: (dept: string, formId = "") => call<{ runs: FormRun[] }>("GET", `/opsit/form-runs${q({ dept, form: formId })}`),
  formSave: (f: { id?: string; form: string; dept: string; values: Record<string, string>; rows?: string[][]; close?: boolean }) => call<FormRun>("POST", "/opsit/form-runs", f),

  captures: (dept: string) => call<{ captures: Capture[] }>("GET", `/opsit/captures${q({ dept })}`),
  capture: (b: { dept: string; kind: string; shift?: string; text?: string; image?: Blob; name?: string }) => {
    const fd = new FormData();
    fd.append("dept", b.dept); fd.append("kind", b.kind);
    if (b.shift) fd.append("shift", b.shift);
    if (b.text) fd.append("text", b.text);
    if (b.image) fd.append("image", b.image, b.name || "foto.jpg");
    return form<Capture>("/opsit/captures", fd);
  },
  capture_get: (id: string) => call<Capture>("GET", `/opsit/captures/${e(id)}`),
  noticeDraft: (text: string) => call<MaintNotice>("POST", "/opsit/captures/notice-draft", { text }),
  confirm: (id: string, b: { header?: string[]; rows?: string[][]; ack_flags?: boolean; ack_warning?: boolean; notice?: MaintNotice }) => call<Capture>("POST", `/opsit/captures/${e(id)}/confirm`, b),
  discard: (id: string) => call("POST", `/opsit/captures/${e(id)}/discard`, {}),
  reconcile: (id: string, tolerancePct: number) => call<Reconciliation>("GET", `/opsit/captures/${e(id)}/reconcile${q({ tolerance_pct: tolerancePct })}`),
  patterns: (dept: string) => call<{ patterns: Pattern[] }>("GET", `/opsit/count-patterns${q({ dept })}`),
  downloadCapture: async (id: string) => download(`/opsit/captures/${e(id)}/export`, "captura.csv"),

  sops: (dept: string) => call<{ sops: Sop[] }>("GET", `/opsit/sops${q({ dept })}`),
  importSop: (dept: string, file: File) => { const fd = new FormData(); fd.append("dept", dept); fd.append("file", file, file.name); return form<Sop>("/opsit/sops/import", fd); },
  sop: (id: string) => call<Sop>("GET", `/opsit/sops/${e(id)}`),
  publishSop: (id: string, b: { owner_id: string; review_by: string; ack_safety: boolean }) => call<Sop>("POST", `/opsit/sops/${e(id)}/publish`, b),
  startRun: (id: string) => call<SopRun>("POST", `/opsit/sops/${e(id)}/runs`, {}),
  run: (id: string) => call<SopRun>("GET", `/opsit/runs/${e(id)}`),
  runStep: (id: string, n: number, na: boolean, note: string) => call<SopRun>("POST", `/opsit/runs/${e(id)}/steps/${n}`, { na, note }),
  validity: (dept: string) => call<{ documents: ValidityRow[] }>("GET", `/opsit/validity${q({ dept })}`),
  setValidity: (b: { key: string; name?: string; dept: string; owner_id: string; review_by: string; version?: number; superseded_by?: string }) => call("PUT", "/opsit/validity", b),

  tickets: (status = "") => call<{ tickets: Ticket[] }>("GET", `/opsit/tickets${q({ status })}`),
  openTicket: (b: { title: string; description: string; impact: number; urgency: number; source?: string }) => call<Ticket>("POST", "/opsit/tickets", b),
  ticket: (id: string) => call<Ticket>("GET", `/opsit/tickets/${e(id)}`),
  note: (id: string, text: string, internal = false) => call<Ticket>("POST", `/opsit/tickets/${e(id)}/notes`, { text, internal }),
  setStatus: (id: string, status: string, assignee = "") => call<Ticket>("POST", `/opsit/tickets/${e(id)}/status`, { status, assignee }),

  templates: () => call<{ templates: Template[] }>("GET", "/opsit/access/templates"),
  saveTemplate: (b: { scope: string; key: string; label: string; items: TemplateItem[] }) => call<Template>("PUT", "/opsit/access/templates", b),
  accessRequests: (status = "") => call<{ requests: AccessRequest[] }>("GET", `/opsit/access/requests${q({ status })}`),
  requestAccess: (b: { kind: string; subject_id: string; items: { system: string; level?: string; max_days?: number }[]; note?: string }) => call<AccessRequest>("POST", "/opsit/access/requests", b),
  approveAccess: (id: string, note = "", conflict = "") => call<AccessRequest>("POST", `/opsit/access/requests/${e(id)}/approve`, { note, conflict_note: conflict }),
  rejectAccess: (id: string, reason: string) => call<AccessRequest>("POST", `/opsit/access/requests/${e(id)}/reject`, { reason }),
  doneAccess: (id: string, idx: number, evidence: string, skip = false) => call<AccessRequest>("POST", `/opsit/access/requests/${e(id)}/items/${idx}/done`, { evidence, skip }),
  evidence: (id: string) => download(`/opsit/access/requests/${e(id)}/evidence`, "evidencia-accesos.csv"),
  ghosts: () => call<{ ghosts: Ghost[] }>("GET", "/opsit/access/ghosts"),
  expiring: (days = 30) => call<{ grants: { subject_id: string; system: string; expires_at?: string }[] }>("GET", `/opsit/access/expiring${q({ days })}`),
  drift: () => call<{ drift: Drift[] }>("GET", "/opsit/access/drift"),

  windows: () => call<{ windows: ChangeWindow[] }>("GET", "/opsit/changes/windows"),
  saveWindow: (w: { kind: string; title: string; start: string; end: string }) => call<ChangeWindow>("POST", "/opsit/changes/windows", w),
  deleteWindow: (id: string) => call("DELETE", `/opsit/changes/windows/${e(id)}`),
  rfcs: (status = "") => call<{ rfcs: Rfc[] }>("GET", `/opsit/changes/rfcs${q({ status })}`),
  saveRfc: (b: Record<string, unknown>) => call<Rfc>("POST", "/opsit/changes/rfcs", b),
  submitRfc: (id: string) => call<Rfc>("POST", `/opsit/changes/rfcs/${e(id)}/submit`, {}),
  decideRfc: (id: string, approve: boolean, note = "") => call<Rfc>("POST", `/opsit/changes/rfcs/${e(id)}/decide`, { approve, note }),
  closeRfc: (id: string, ok: boolean, result: string) => call<Rfc>("POST", `/opsit/changes/rfcs/${e(id)}/close`, { ok, result }),
  agenda: () => call<{ agenda: Rfc[] }>("GET", "/opsit/changes/agenda"),

  handoffs: () => call<{ handoffs: Handoff[] }>("GET", "/opsit/handoffs"),
  prepareHandoff: (b: Record<string, unknown>) => call<Handoff>("POST", "/opsit/handoffs", b),
  confirmHandoff: (id: string, title: string, description: string) => call<Handoff>("POST", `/opsit/handoffs/${e(id)}/confirm`, { title, description }),
  sendHandoff: (id: string) => call<Handoff>("POST", `/opsit/handoffs/${e(id)}/send`, {}),
  sentHandoff: (id: string, ref: string) => call<Handoff>("POST", `/opsit/handoffs/${e(id)}/sent`, { ref }),

  importAssets: (file: File) => { const fd = new FormData(); fd.append("file", file, file.name); return form<ImportResult>("/opsit/inventory/assets", fd); },
  importLicenses: (file: File) => { const fd = new FormData(); fd.append("file", file, file.name); return form<ImportResult>("/opsit/inventory/licenses", fd); },
  inventory: () => call<Inventory>("GET", "/opsit/inventory"),

  metricsOps: (dept: string, days = 30) => call<MetricsView>("GET", `/opsit/metrics/ops${q({ dept, days })}`),
  metricsIt: (days = 30) => call<MetricsView>("GET", `/opsit/metrics/it${q({ days })}`),
};

async function download(path: string, name: string) {
  const res = await authFetch(`${API_URL}${path}`, { cache: "no-store" });
  if (!res.ok) throw new ApiError(`GET ${path} -> ${res.status}`, res.status);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
