/** «Mi plantilla» and the glossary: types of the API (backend/internal/api/doc_templates.go) and the pure rules of the screens. */

export type TemplateStatus = "draft" | "active" | "retired";
export type TemplateScope = "office" | "person";

export interface ColMap { col: string; header: string; field?: string; type: string; required?: boolean; overwrite_formula?: boolean }
export interface SheetMap { sheet: string; header_row: number; first_data_row: number; last_data_row: number; total_row?: number; table: string; columns: ColMap[] }
export interface CellMap { sheet: string; cell: string; field: string; type: string; required?: boolean; overwrite_formula?: boolean }
export interface FieldMap { name: string; kind: string; type: string; required: boolean; label?: string }
export interface Mapping { sheets?: SheetMap[]; cells?: CellMap[]; fields?: FieldMap[] }

export interface SheetInfo { name: string; hidden?: boolean; protected?: boolean; rows: number; header_row: number; total_row?: number; formulas: number; merged?: string[]; columns?: { col: string; header: string; kind: string; formula?: string }[] }
export interface DocxInfo { placeholders?: string[]; table_fields?: string[]; controls?: string[]; bookmarks?: string[]; styles?: string[]; headers: number; footers: number; tables: number; numbered?: boolean; images: number }
export interface Analysis { format: string; sheets?: SheetInfo[]; docx?: DocxInfo; warnings?: string[] }

export interface DocTemplate {
  id: string; scope: TemplateScope; ref: string; office_name?: string; name: string; description?: string; format: string; uses: string[];
  status: TemplateStatus; version: number; file_name: string; size: number; analysis: Analysis; mapping: Mapping; confirmed: boolean;
  created_by: string; created_at: string; updated_at: string; can_write: boolean;
}
export interface TemplateVersion { template_id: string; version: number; file_name: string; size: number; confirmed: boolean; note?: string; created_by: string; created_at: string }
export interface CheckItem { level: "error" | "warn" | "info"; code: string; key?: string; args?: string[]; where?: string; message: string }
export interface CheckResult { ok: boolean; errors: number; warnings: number; items: CheckItem[] }

export interface GlossaryTerm { id: string; scope: string; ref: string; country: string; term: string; definition: string; aliases: string[]; forbidden: string[]; source: string; pack?: string }
export interface GlossaryView { scope: string; ref: string; name: string; terms: GlossaryTerm[]; countries: string[]; can_write: boolean }
export interface GlossaryPack { id: string; department: string; country: string; name: string; count: number }
export interface ImportResult { added: number; skipped: number; invalid: number; problems?: string[] }

/** Excel and Word only (PowerPoint arrives with its own handler); macros are refused by the server too. */
export const TEMPLATE_EXT = [".xlsx", ".docx"];
export const REFUSED_EXT = [".xlsm", ".xlsb", ".xltm", ".docm", ".dotm", ".pptm"];
export const MAX_TEMPLATE_MB = 20;

/** Checks a file before uploading it: the sentence key to show, or "" when it can go. */
export function uploadProblem(name: string, size: number): string {
  const n = name.toLowerCase();
  if (REFUSED_EXT.some((e) => n.endsWith(e))) return "dtp.err.macro";
  if (!TEMPLATE_EXT.some((e) => n.endsWith(e))) return "dtp.err.type";
  if (size <= 0) return "dtp.err.empty";
  if (size > MAX_TEMPLATE_MB * 1024 * 1024) return "dtp.err.big";
  return "";
}

export function parseUses(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const p of raw.split(/[,;\n]/)) {
    const v = p.trim();
    const k = v.toLowerCase();
    if (v && !seen.has(k)) { seen.add(k); out.push(v); }
  }
  return out;
}

export function parseWords(raw: string): string[] { return parseUses(raw); }

/** What the person still has to decide before the template is used: columns left without a name, none required, no table. */
export function mappingIssues(m: Mapping): string[] {
  const out: string[] = [];
  const tables = m.sheets ?? [];
  const cells = m.cells ?? [];
  const fields = m.fields ?? [];
  if (!tables.length && !cells.length && !fields.length) out.push("dtp.issue.nothing");
  for (const s of tables) {
    const named = s.columns.filter((c) => c.field);
    if (!named.length) out.push("dtp.issue.nocols");
    const seen = new Set<string>();
    for (const c of named) {
      const k = (c.field ?? "").toLowerCase();
      if (seen.has(k)) { out.push("dtp.issue.dupe"); break; }
      seen.add(k);
    }
  }
  return [...new Set(out)];
}

export function setColumn(m: Mapping, sheetIdx: number, colIdx: number, patch: Partial<ColMap>): Mapping {
  const sheets = (m.sheets ?? []).map((s, i) => (i !== sheetIdx ? s : { ...s, columns: s.columns.map((c, j) => (j === colIdx ? { ...c, ...patch } : c)) }));
  return { ...m, sheets };
}

export function setField(m: Mapping, idx: number, patch: Partial<FieldMap>): Mapping {
  return { ...m, fields: (m.fields ?? []).map((f, i) => (i === idx ? { ...f, ...patch } : f)) };
}

export const STATUS_KEY: Record<TemplateStatus, string> = { draft: "dtp.status.draft", active: "dtp.status.active", retired: "dtp.status.retired" };

export function sizeLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export const COUNTRIES: { code: string; name: string }[] = [
  { code: "MX", name: "México" }, { code: "ES", name: "España" }, { code: "CO", name: "Colombia" }, { code: "AR", name: "Argentina" },
  { code: "CL", name: "Chile" }, { code: "PE", name: "Perú" }, { code: "US", name: "Estados Unidos" }, { code: "BR", name: "Brasil" },
];

/** Terms shown for a filter ("" = all): a term without country applies everywhere. */
export function visibleTerms(terms: GlossaryTerm[], country: string, q: string): GlossaryTerm[] {
  const needle = q.trim().toLowerCase();
  return terms
    .filter((t) => !country || !t.country || t.country === country)
    .filter((t) => !needle || [t.term, t.definition, ...t.aliases, ...t.forbidden].some((x) => x.toLowerCase().includes(needle)))
    .sort((a, b) => a.term.localeCompare(b.term, "es"));
}

/** The message the server wrote (it is already plain Spanish), else "". */
export function serverMessage(e: unknown): string {
  const b = (e as { body?: { message?: unknown; error?: unknown } } | null)?.body;
  if (b && typeof b.message === "string" && b.message) return b.message;
  if (b && typeof b.error === "string" && /\s/.test(b.error)) return b.error;
  return "";
}
