// Pure logic of the finance report panel (backend/internal/api/finreport.go, POST /finance/report). No React, no network.

export type FinKind = "cfdi_register" | "reconcile" | "polizas" | "contabilidad_electronica";
export const FIN_KINDS: FinKind[] = ["cfdi_register", "reconcile", "polizas", "contabilidad_electronica"];

/** The role each file plays in a kind ("" = any file; reconcile needs a bank statement and a ledger). */
export function rolesFor(kind: FinKind): string[] {
  return kind === "reconcile" ? ["bank", "ledger"] : [""];
}

export interface FinMapping {
  header_row: number;
  cols: Record<string, number>;
  decimal?: string;
  invert_sign?: boolean;
}

/** The fields a person can map, by header; amount OR debit+credit. */
export const MAP_FIELDS = ["date", "description", "reference", "amount", "debit", "credit", "balance"] as const;
export type MapField = (typeof MAP_FIELDS)[number];

/** A mapping from the picks of the mapping screen (field -> column index, "" = none). Returns null when it is not enough:
 * a date and an amount (or debit and credit) are required. */
export function mappingFromPicks(picks: Partial<Record<MapField, number | "">>, headerRow = 0): FinMapping | null {
  const cols: Record<string, number> = {};
  for (const f of MAP_FIELDS) {
    const v = picks[f];
    if (typeof v === "number" && Number.isInteger(v) && v >= 0) cols[f] = v;
  }
  const money = "amount" in cols || ("debit" in cols && "credit" in cols);
  if (!("date" in cols) || !money) return null;
  return { header_row: headerRow, cols };
}

/** The column names to offer in the picker: the header when there is one, else "Columna N". */
export function columnLabels(headers: string[], width: number, colLabel: (n: number) => string): string[] {
  const out: string[] = [];
  for (let i = 0; i < Math.max(width, headers.length); i++) {
    const h = (headers[i] ?? "").trim();
    out.push(h !== "" ? h : colLabel(i + 1));
  }
  return out;
}

/** The form to send: kind, args, mappings and the files under their role. */
export function buildForm(kind: FinKind, files: { role: string; file: File }[], args: Record<string, unknown>, mappings: Record<string, FinMapping>): FormData {
  const fd = new FormData();
  fd.set("kind", kind);
  fd.set("args", JSON.stringify(args));
  fd.set("mappings", JSON.stringify(mappings));
  for (const f of files) fd.append(f.role || "file", f.file, f.file.name);
  return fd;
}

export interface FinReportAnswer {
  summary?: string;
  data?: Record<string, unknown>;
  warnings?: string[];
  pending?: number;
  files?: { name: string; content_base64: string }[];
  review_id?: string;
  review_note?: string;
  template_note?: string;
  code?: string;
  role?: string;
  headers?: string[];
  preview?: string[][];
}

/** What to do with an answer: show the mapping screen, or offer the files. */
export function nextStep(a: FinReportAnswer): "mapping" | "done" | "empty" {
  if (a.code === "needs_mapping") return "mapping";
  return a.files && a.files.length > 0 ? "done" : "empty";
}

/** Bytes of a base64 file, for the download. */
export function decodeBase64(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** Suggested matches wait for a person: the text key of the notice. */
export function pendingKey(pending: number): "" | "finreport.pending" {
  return pending > 0 ? "finreport.pending" : "";
}

// ---- department, chat and watched-folder helpers ----

const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/** A finance-type department: its name or the name of a department above it speaks of finance, accounting, treasury,
 * payables, receivables, taxes or purchasing (the panel is offered there; nothing is hidden from anybody else by this,
 * the server decides who reads what). */
export function isFinanceDepartment(names: string[]): boolean {
  return names.some((n) => /(finanz|financ|contab|account|tesorer|treasur|cuentas por (pagar|cobrar)|payable|receivable|cobranza|fiscal|impuesto|tax|compras|purchas|procure|controller)/.test(norm(n)));
}

/** What to suggest in the chat when the files being attached look like finance files; null = nothing to suggest. */
export function financeSuggestion(names: string[]): "register" | "statement" | null {
  const lower = names.map((n) => n.toLowerCase());
  if (lower.some((n) => /\.(sta|mt940|c43|n43|aeb43|camt)$/.test(n) || /camt[._-]?053/.test(n))) return "statement";
  if (lower.some((n) => n.endsWith(".zip") || n.endsWith(".xml"))) return "register";
  return null;
}

/** The instruction of a watched folder: a new file in it is read by the department's assistant, which builds the register
 * (invoices) or the reconciliation inputs (statements) with the deterministic tool and leaves the result in `outFolder`. */
export function watchInstruction(folder: string, outFolder: string): string {
  return [
    `Llegó un archivo nuevo a la carpeta vigilada ${folder}.`,
    "Si es un ZIP o un XML de facturas (CFDI o Facturae), arma el registro de facturas con fs.finance_report (kind cfdi_register) usando ese archivo y todas las facturas de la carpeta, y guárdalo en " + outFolder + ".",
    "Si es un estado de cuenta (MT940, CAMT.053, Norma 43, CSV o Excel), dilo y pregunta con qué auxiliar conciliarlo; no inventes cifras.",
    "Las cifras las calcula la herramienta: repítelas tal cual. Avisa qué facturas hay que revisar (duplicadas, PPD sin complemento de pago, receptor distinto). No registres nada en ningún sistema.",
  ].join(" ");
}

/** The name and body of the folder trigger for a department. */
export function watchTrigger(folder: string, outFolder: string): { name: string; kind: "folder"; folder_path: string; instruction: string } {
  return { name: "Registro de facturas de " + folder.split("/").filter(Boolean).pop(), kind: "folder", folder_path: folder, instruction: watchInstruction(folder, outFolder) };
}

/** A path inside the department's folder, for the watch screen: the person writes the last part. */
export function folderUnder(base: string, name: string): string {
  const clean = name.replace(/\\/g, "/").split("/").map((p) => p.trim()).filter((p) => p && p !== "." && p !== "..").join("/");
  const b = base.replace(/\/+$/, "");
  return clean ? `${b}/${clean}` : b;
}

// ---- the review of a reconciliation ----

export interface ReviewItem { id: string; source: string; date: string; amount: number; ref: string; text: string }
export interface ReviewPair { id: string; layer: string; a: ReviewItem[]; b: ReviewItem[]; diff: number; days: number; reason: string; reason_code?: string; reason_args?: string[]; confirmed_by?: string }

/** Which suggestions are ticked and what each tick means; sends only what was decided. */
export type Choice = "confirm" | "reject" | "";
export function decisionBody(choices: Record<string, Choice>): { confirm: string[]; reject: string[] } {
  const confirm: string[] = [], reject: string[] = [];
  for (const [id, c] of Object.entries(choices).sort(([a], [b]) => (a < b ? -1 : 1))) {
    if (c === "confirm") confirm.push(id);
    else if (c === "reject") reject.push(id);
  }
  return { confirm, reject };
}

/** Sets the same choice on every pair in view (the batch buttons). */
export function setAll(pairs: ReviewPair[], c: Choice): Record<string, Choice> {
  const out: Record<string, Choice> = {};
  for (const p of pairs) out[p.id] = c;
  return out;
}

/** Pairs whose amounts are identical (diff 0) and dates within `days`: the ones a person can confirm at once. */
export function easyPairs(pairs: ReviewPair[], days = 3): ReviewPair[] {
  return pairs.filter((p) => p.diff === 0 && p.days <= days);
}

/** Money as the person reads it, from the number the server computed in cents (no arithmetic here). */
export function money(n: number, locale = "es-MX"): string {
  return new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
}

export const decidedCount = (c: Record<string, Choice>): number => Object.values(c).filter((x) => x !== "").length;

// ---- the saved bank mappings ----

export interface SavedMapping { account: string; role: "bank" | "ledger"; mapping: FinMapping }

/** The picks of the mapping screen from a stored mapping (to edit it). */
export function picksFromMapping(m: FinMapping): Partial<Record<MapField, number | "">> {
  const out: Partial<Record<MapField, number | "">> = {};
  for (const f of MAP_FIELDS) if (typeof m.cols[f] === "number") out[f] = m.cols[f];
  return out;
}

/** What the person typed as an account: a short label without slashes or control characters. */
export function cleanAccount(s: string): string {
  return s.replace(/[\u0000-\u001f/\\?#%]/g, "").trim().slice(0, 80);
}
