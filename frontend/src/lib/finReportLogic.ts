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
