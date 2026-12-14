// Pure logic of the "Biblioteca de pedidos": ready-to-use requests with blanks ({{cliente}}, {{mes}}).
// Contract: backend/internal/api/request_library.go and internal/requestlib (the server decides who sees what).

export type LibStatus = "private" | "proposed" | "published" | "archived";

export interface LibItem {
  id: string;
  title: string;
  text: string;
  office_id: string; // "" private, "general" the whole company, otherwise the department id
  agent_id: string;
  status: LibStatus;
  author: string;
  uses: number;
  fields: string[];
  mine: boolean;
  can_edit: boolean;
  /** The guided form (typed fields; backend/internal/requestlib/forms.go): one per blank, text when the leader typed none. */
  form?: unknown[];
  /** True when at least one blank has a type other than plain text: the library then opens the form instead of the blanks list. */
  guided?: boolean;
  version?: number;
  created_at: string;
  updated_at: string;
}

export interface LibInput { title: string; text: string; agent_id: string; office_id?: string; schema?: unknown[] }

export const MAX_TITLE = 120;
export const MAX_TEXT = 4000;
export const MAX_FIELDS = 12;
export const GENERAL = "general";

/** The blanks of a text, in order of appearance, without repeats: «{{cliente}}» -> "cliente". */
export function fieldsOf(text: string): string[] {
  const out: string[] = [];
  for (const m of text.matchAll(/\{\{([^{}\n]*?)\}\}/g)) {
    const name = m[1].trim();
    if (name && !out.includes(name)) out.push(name);
  }
  return out;
}

/** The text with every blank replaced by what the person wrote. A blank left empty stays visible so nothing goes out half-filled by accident. */
export function fillText(text: string, values: Record<string, string>): string {
  return text.replace(/\{\{([^{}\n]*?)\}\}/g, (all, raw: string) => {
    const v = (values[raw.trim()] ?? "").trim();
    return v ? v : all;
  });
}

/** The blanks still empty. */
export function missingFields(fields: string[], values: Record<string, string>): string[] {
  return fields.filter((f) => !(values[f] ?? "").trim());
}

/** "cliente_final" -> "Cliente final": the label of a blank. */
export function fieldLabel(name: string): string {
  const s = name.replace(/[_-]+/g, " ").trim();
  return s ? s[0].toUpperCase() + s.slice(1) : name;
}

export type LibProblem = "title" | "titleLong" | "text" | "textLong" | "fields";

/** What is wrong with a request before sending it (null: fine). */
export function validate(input: Pick<LibInput, "title" | "text">): LibProblem | null {
  const title = input.title.trim();
  const text = input.text.trim();
  if (!title) return "title";
  if ([...title].length > MAX_TITLE) return "titleLong";
  if (!text) return "text";
  if ([...text].length > MAX_TEXT) return "textLong";
  if (fieldsOf(text).length > MAX_FIELDS) return "fields";
  return null;
}

const plain = (s: string): string => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

/** Search by title and text, without caring about accents or case. */
export function matches(item: Pick<LibItem, "title" | "text">, q: string): boolean {
  const n = plain(q).trim();
  return !n || plain(`${item.title} ${item.text}`).includes(n);
}

export interface LibGroup { key: "mine" | "office" | "company" | "proposed"; office_id: string; items: LibItem[] }

/** The picker's sections: the person's department(s), the company, their own. Most used first inside each. */
export function groupForPicker(items: LibItem[], q: string, myOffices: string[]): LibGroup[] {
  const shown = items.filter((i) => i.status !== "archived" && matches(i, q));
  const byUse = (a: LibItem, b: LibItem) => b.uses - a.uses || a.title.localeCompare(b.title);
  const groups: LibGroup[] = [];
  for (const o of myOffices) {
    if (o === GENERAL) continue;
    const l = shown.filter((i) => i.status === "published" && i.office_id === o).sort(byUse);
    if (l.length) groups.push({ key: "office", office_id: o, items: l });
  }
  const company = shown.filter((i) => i.status === "published" && i.office_id === GENERAL).sort(byUse);
  if (company.length) groups.push({ key: "company", office_id: GENERAL, items: company });
  const mine = shown.filter((i) => i.status === "private" || (i.status === "proposed" && i.mine)).sort(byUse);
  if (mine.length) groups.push({ key: "mine", office_id: "", items: mine });
  return groups;
}

/** Published ones that nobody has used yet: the lead may want to look at them. */
export function unused(items: LibItem[]): number {
  return items.filter((i) => i.status === "published" && i.uses === 0).length;
}

/** The management list: proposals first (they wait for the lead), then published by use, archived last. */
export function sortForManager(items: LibItem[]): LibItem[] {
  const rank: Record<LibStatus, number> = { proposed: 0, published: 1, private: 2, archived: 3 };
  return [...items].sort((a, b) => rank[a.status] - rank[b.status] || b.uses - a.uses || a.title.localeCompare(b.title));
}

/** Reads one row of the API with every field defaulted (an older or odd answer never breaks the screen). */
export function normalizeItem(raw: unknown): LibItem {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const s = (v: unknown) => (typeof v === "string" ? v : "");
  const status = (["private", "proposed", "published", "archived"] as const).find((x) => x === r.status) ?? "private";
  const text = s(r.text);
  return {
    id: s(r.id), title: s(r.title), text, office_id: s(r.office_id), agent_id: s(r.agent_id), status, author: s(r.author),
    uses: typeof r.uses === "number" ? r.uses : 0,
    fields: Array.isArray(r.fields) ? r.fields.filter((x): x is string => typeof x === "string") : fieldsOf(text),
    form: Array.isArray(r.form) ? r.form : undefined,
    guided: Array.isArray(r.form) && r.form.some((f) => (f as { type?: string })?.type && (f as { type?: string }).type !== "text"),
    version: typeof r.version === "number" ? r.version : undefined,
    mine: r.mine === true, can_edit: r.can_edit === true, created_at: s(r.created_at), updated_at: s(r.updated_at),
  };
}
