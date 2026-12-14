/** Pure logic of «Ventas y servicio», the tab of «Mi departamento» for sales and customer-service departments: which
 *  departments get it, which sections each person sees, the state of an SLA clock and what a batch approval may include.
 *  The server decides everything (who sees which department, who approves); this only decides what to draw.
 *  Contract: backend/internal/api/sales_service.go. Tests: salesLogic.test.mjs. */

export interface SalesClock { due: string; paused: boolean; done_at?: string; warned: boolean; breached: boolean; remaining_ns?: number }
export interface SalesCase {
  id: string; number: string; office_id: string; channel: string; customer: string; subject: string; category: string; priority: string;
  status: string; owner_id?: string; messages: { at: string; from: string; by?: string; text: string }[];
  first_response: SalesClock; resolution: SalesClock; needs_person: boolean;
  handoff?: { at: string; by: string; reason: string; summary: string }; created_at: string; updated_at: string;
}
export interface SalesChange {
  id: string; profile: string; object: string; record_id: string; record_name: string; owner_id: string; field: string; old_value: string;
  new_value: string; reason: string; reason_code?: string; reason_args?: string[]; source: string; batch_id?: string; status: string; proposed_at: string; error?: string;
}

/** Departments that get the tab: by the words their name uses (sales, customer service, support, after-sales...). */
const SALES_WORDS = /\b(ventas?|comercial|servicio a(?:l)? cliente|servicio|soporte|atencion|clientes?|postventa|cuentas clave|sales|support|customer|success)\b/;
const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
export const isSalesDept = (name: string | undefined | null): boolean => SALES_WORDS.test(fold(String(name ?? "")));

export const SALES_SECTIONS = ["cases", "prices", "crm", "kb", "matrix", "profeco", "renewals", "forecast", "surveys"] as const;
export type SalesSection = (typeof SALES_SECTIONS)[number];

/** What each section needs: the people of the department work cases and propose; the leader configures and approves. */
const LEADER_ONLY: SalesSection[] = ["matrix"];
export function visibleSections(canManage: boolean): SalesSection[] {
  return SALES_SECTIONS.filter((s) => canManage || !LEADER_ONLY.includes(s));
}
export function resolveSection(raw: string | null | undefined, visible: SalesSection[]): SalesSection {
  const k = String(raw ?? "").toLowerCase();
  return (visible as string[]).includes(k) ? (k as SalesSection) : visible[0];
}

export type ClockState = "done" | "paused" | "breached" | "warning" | "ok" | "none";
/** The state of one clock. Warning = less than two hours of calendar time left (the server flags the business-hours
 *  warning; this is only the colour). */
export function clockState(c: SalesClock | undefined, now: number): ClockState {
  if (!c || !c.due || c.due.startsWith("0001")) return "none";
  if (c.done_at) return "done";
  if (c.paused) return "paused";
  const due = Date.parse(c.due);
  if (c.breached || (Number.isFinite(due) && now > due)) return "breached";
  if (c.warned || (Number.isFinite(due) && due - now < 2 * 3600_000)) return "warning";
  return "ok";
}

/** «2 h 10 min» / «1 d 3 h» / «vencido hace 40 min» as parts for i18n: {n, unit} with unit d|h|min and `late`. */
export function remainingParts(c: SalesClock, now: number): { n: number; unit: "d" | "h" | "min"; late: boolean } {
  const due = Date.parse(c.due);
  const ms = Number.isFinite(due) ? due - now : 0;
  const late = ms < 0, a = Math.abs(ms);
  if (a >= 24 * 3600_000) return { n: Math.floor(a / (24 * 3600_000)), unit: "d", late };
  if (a >= 3600_000) return { n: Math.floor(a / 3600_000), unit: "h", late };
  return { n: Math.max(1, Math.floor(a / 60_000)), unit: "min", late };
}

const PRIORITY_RANK: Record<string, number> = { urgent: 0, high: 1, normal: 2, low: 3 };
const CLOSED = new Set(["solved", "closed"]);

/** The inbox order: asked-for-a-person first, then breached, then the sooner due, then priority. Closed ones last. */
export function inboxOrder(cases: SalesCase[], now: number): SalesCase[] {
  const rank = (c: SalesCase) => (CLOSED.has(c.status) ? 9 : c.needs_person ? 0 : clockState(c.resolution, now) === "breached" || clockState(c.first_response, now) === "breached" ? 1 : 2);
  return [...cases].sort((a, b) => rank(a) - rank(b)
    || (PRIORITY_RANK[a.priority] ?? 4) - (PRIORITY_RANK[b.priority] ?? 4)
    || Date.parse(a.resolution.due) - Date.parse(b.resolution.due));
}

/** What a person may approve in batch: the proposed changes of records they own. The server enforces it; the button only
 *  offers what will go through. */
export const batchable = (changes: SalesChange[], userId: string): SalesChange[] =>
  changes.filter((c) => c.status === "proposed" && !!userId && c.owner_id === userId);

/** Groups the pending changes by the person who answers for the record, the one with the most first. */
export function byOwner(changes: SalesChange[]): { owner: string; items: SalesChange[] }[] {
  const m = new Map<string, SalesChange[]>();
  for (const c of changes.filter((x) => x.status === "proposed")) m.set(c.owner_id, [...(m.get(c.owner_id) ?? []), c]);
  return [...m].map(([owner, items]) => ({ owner, items })).sort((a, b) => b.items.length - a.items.length);
}

/** A number of money as the person reads it. */
export const money = (n: number, cur = "MXN", locale = "es-MX"): string => {
  try { return new Intl.NumberFormat(locale, { style: "currency", currency: cur || "MXN", maximumFractionDigits: 2 }).format(n); } catch { return String(n); }
};

/** A file picked by the person as the API takes it (`data_base64`), without the data: prefix. */
export function base64Of(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** Matrix rows as the form draft ("" = any): reason and tier of a compensation rule, with amounts as text. */
export interface CompDraft { reason: string; tier: string; auto: string; direction: string }
export interface CompRule { reason?: string; customer_tier?: string; auto_up_to: number; direction_above?: number; approver?: unknown; deadline_hours?: number }
export const compToDraft = (r: CompRule): CompDraft => ({ reason: r.reason ?? "", tier: r.customer_tier ?? "", auto: String(r.auto_up_to ?? 0), direction: r.direction_above ? String(r.direction_above) : "" });
/** Draft -> rule, keeping what the form does not edit (approver, deadline). null + a message key when it is not valid. */
export function draftToComp(d: CompDraft, base?: CompRule): { rule?: CompRule; err?: string } {
  const auto = Number(d.auto.replace(",", "."));
  const dir = d.direction.trim() === "" ? 0 : Number(d.direction.replace(",", "."));
  if (!Number.isFinite(auto) || auto < 0) return { err: "sv.matrix.err.auto" };
  if (!Number.isFinite(dir) || dir < 0 || (dir > 0 && dir < auto)) return { err: "sv.matrix.err.direction" };
  const rule: CompRule = { ...(base ?? {}), auto_up_to: auto };
  const set = (k: "reason" | "customer_tier", v: string) => { if (v.trim()) rule[k] = v.trim(); else delete rule[k]; };
  set("reason", d.reason); set("customer_tier", d.tier);
  if (dir > 0) rule.direction_above = dir; else delete rule.direction_above;
  return { rule };
}
