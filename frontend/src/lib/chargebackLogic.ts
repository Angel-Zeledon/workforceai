// Logic of «Imputación» (showback / chargeback by cost centre). Pure functions: the server decides who may see, set, close or
// export; the screen only presents what it is given. Run the tests with: node --test src/lib/chargebackLogic.test.mjs

export type SharedRule = "none" | "by_usage" | "by_headcount";
export const RULES: SharedRule[] = ["none", "by_usage", "by_headcount"];

export interface CbDept {
  id: string; name: string; parent_id?: string; centre: string; gl_account: string; headcount: number;
  direct: number; shared: number; late: number; total: number;
}
export interface CbLine {
  department_id: string; department_name: string; agent_id?: string; agent_name?: string; kind: string; amount: number;
}
export interface CbCentre { code: string; gl_account: string; departments: string[]; total: number }
export interface CbReport {
  period: string; from: string; to: string; currency: string; status: "open" | "closed"; closed_at?: string; closed_by?: string;
  rule: SharedRule; total: number; shared_pool: number; unallocated: number; missing: number;
  departments: CbDept[]; lines: CbLine[]; centres: CbCentre[];
}
export interface CbView {
  report: CbReport; scope: "all" | "branch";
  can_set_centres: boolean; can_close: boolean; can_set_rule: boolean; can_export: boolean;
}
export interface CbLogEntry { id: string; period: string; action: "close" | "reopen"; actor: string; reason?: string; total: number; currency: string; at: string }

/** The last n months, newest first, as YYYY-MM (UTC), starting at the month of `now`. */
export function periodOptions(now: Date, n = 12): string[] {
  const out: string[] = [];
  for (let i = 0; i < n; i++) {
    const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - i, 1));
    out.push(`${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`);
  }
  return out;
}

/** True when the month has ended (a month can only be closed after it ended). */
export function periodEnded(period: string, now: Date): boolean {
  const [y, m] = period.split("-").map(Number);
  if (!y || !m) return false;
  return Date.UTC(y, m, 1) <= now.getTime();
}

/** "2026-11" as «noviembre de 2026» in the language of the screen. */
export function periodLabel(period: string, locale: "es" | "en" | "pt"): string {
  const [y, m] = period.split("-").map(Number);
  if (!y || !m) return period;
  const tag = locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR";
  return new Intl.DateTimeFormat(tag, { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(Date.UTC(y, m - 1, 1)));
}

/** The same code rule as the server (1-32 letters, digits, dot, dash, slash, colon; the first one a letter or digit). */
export const CODE_RE = /^[A-Za-z0-9][A-Za-z0-9._/:-]{0,31}$/;
export function codeError(code: string, gl: string): "" | "code" | "gl" {
  const c = code.trim(), g = gl.trim();
  if (c === "") return ""; // an empty code removes the centre
  if (!CODE_RE.test(c)) return "code";
  if (g !== "" && !CODE_RE.test(g)) return "gl";
  return "";
}

/** A reason to open a closed month needs at least five characters (the server asks the same). */
export const reasonOk = (s: string) => [...s.trim()].length >= 5 && [...s.trim()].length <= 500;

/** The departments in tree order (a parent, then what hangs from it) with their depth; the ones whose parent is not in the list are roots. */
export function treeRows<T extends { id: string; parent_id?: string }>(rows: T[]): (T & { depth: number })[] {
  const ids = new Set(rows.map((r) => r.id));
  const kids = new Map<string, T[]>();
  const roots: T[] = [];
  for (const r of rows) {
    if (r.parent_id && ids.has(r.parent_id) && r.parent_id !== r.id) kids.set(r.parent_id, [...(kids.get(r.parent_id) ?? []), r]);
    else roots.push(r);
  }
  const out: (T & { depth: number })[] = [];
  const seen = new Set<string>();
  const walk = (r: T, depth: number) => {
    if (seen.has(r.id) || depth > 32) return;
    seen.add(r.id);
    out.push({ ...r, depth });
    for (const c of kids.get(r.id) ?? []) walk(c, depth + 1);
  };
  roots.forEach((r) => walk(r, 0));
  return out;
}

/** The text key of a kind of cost line. */
export function kindKey(kind: string): string {
  return ["agents", "external", "connections", "shared", "shared_out", "late"].includes(kind) ? `chargeback.kind.${kind}` : "chargeback.kind.agents";
}

/** The lines of one department, the biggest first. */
export function linesOf(lines: CbLine[], dept: string): CbLine[] {
  return lines.filter((l) => l.department_id === dept).sort((a, b) => Math.abs(b.amount) - Math.abs(a.amount));
}

/** The key of the sentence for an error code the server answers (anything else: undefined, the generic note shows). */
export function errorKey(code: string | undefined): string | undefined {
  return code && ["no_contract", "not_ended", "already_closed", "not_closed", "not_latest"].includes(code) ? `chargeback.err.${code}` : undefined;
}

/** A plain amount with two decimals, for a text field. */
export const plainAmount = (n: number) => n.toFixed(2);
