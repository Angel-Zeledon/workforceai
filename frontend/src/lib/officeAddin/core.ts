/**
 * Office add-ins (Word, Excel, PowerPoint, Outlook): the pure part. What each task needs, how a selection becomes the request, how the answer
 * becomes something to write into the document, and the rules that keep the add-in harmless:
 *
 *  - the add-in never talks to a model: it only calls our API (backend/internal/api/m365_addin.go), which routes, checks permissions, budgets,
 *    DLP and audit as the person's own chat would;
 *  - the add-in never sends anything: an Outlook draft is written into the compose window or opens a reply form, and the person sends it;
 *  - what comes back from the agent is data: sheet cells and slides are cleaned (the server already did; this does it again).
 */

export type Host = "word" | "excel" | "powerpoint" | "outlook";
export const HOSTS: Host[] = ["word", "excel", "powerpoint", "outlook"];
export const isHost = (h: string): h is Host => (HOSTS as string[]).includes(h);

export type Needs = "" | "selection" | "thread" | "sheet" | "document";
export type Format = "text" | "sheet" | "slides";
export type ActionId = "copy" | "replaceTracked" | "insert" | "newSheet" | "makeSlides" | "intoDraft" | "replyForm";

export interface TaskDef {
  id: string; host: Host; /** i18n key */ label: string; needs: Needs; instruction: "required" | "optional"; format: Format; actions: ActionId[];
}

const T = (host: Host, id: string, needs: Needs, instruction: TaskDef["instruction"], format: Format, actions: ActionId[]): TaskDef =>
  ({ id, host, label: `m365.task.${host}.${id}`, needs, instruction, format, actions });

export const TASKS: TaskDef[] = [
  T("word", "ask", "selection", "required", "text", ["copy", "insert"]),
  T("word", "summarize", "selection", "optional", "text", ["copy", "insert"]),
  T("word", "rewrite", "selection", "optional", "text", ["replaceTracked", "copy"]),
  T("word", "deliverable", "", "required", "text", ["insert", "copy"]),
  T("word", "cite", "selection", "optional", "text", ["insert", "copy"]),
  T("excel", "analyze", "sheet", "optional", "text", ["copy"]),
  T("excel", "formulas", "sheet", "required", "sheet", ["newSheet"]),
  T("excel", "explain", "sheet", "optional", "text", ["copy"]),
  T("powerpoint", "slides", "", "required", "slides", ["makeSlides"]),
  T("powerpoint", "fromdoc", "document", "optional", "slides", ["makeSlides"]),
  T("outlook", "summarize", "thread", "optional", "text", ["copy"]),
  T("outlook", "draft", "thread", "optional", "text", ["intoDraft", "replyForm", "copy"]),
];

export const tasksFor = (h: Host): TaskDef[] => TASKS.filter((t) => t.host === h);
export const taskOf = (h: Host, id: string): TaskDef | undefined => TASKS.find((t) => t.host === h && t.id === id);

/** The same limits as the server (m365_tasks.go); the server is the one that decides. */
export const LIMITS = { text: 60_000, sheet: 100_000, instruction: 2_000 } as const;

export type Check = { ok: true } | { ok: false; key: string };

/** Whether the request can be made: the key is the i18n message that says what is missing. */
export function validate(task: TaskDef, instruction: string, content: string): Check {
  const limit = task.needs === "sheet" ? LIMITS.sheet : LIMITS.text;
  if (task.needs && !content.trim()) return { ok: false, key: "m365.pane.selectFirst" };
  if ([...content].length > limit) return { ok: false, key: "m365.pane.tooLong" };
  if (!task.needs && !instruction.trim()) return { ok: false, key: "m365.pane.instruction" };
  if (task.instruction === "required" && !instruction.trim()) return { ok: false, key: "m365.pane.instruction" };
  if ([...instruction].length > LIMITS.instruction) return { ok: false, key: "m365.pane.tooLong" };
  return { ok: true };
}

export interface AskBody { host: Host; task: string; text: string; selection: string }
export const askBody = (task: TaskDef, instruction: string, content: string): AskBody => ({ host: task.host, task: task.id, text: instruction.trim(), selection: content });

// ---------------------------------------------------------------- the answer

export interface Answer {
  status: "answered" | "accepted" | "no_agent" | "refused";
  turn_id?: string; agent?: string; agent_name?: string; answer?: string; message?: string; code?: string;
  structured?: { title?: string; cells?: unknown[][]; notes?: string; slides?: { title: string; bullets: string[]; notes: string }[] };
  sources: string[]; request_id?: string; trace_url?: string;
}

/** The pane sentence for why the assistant refused a request (the server sends a code, never its own wording). */
export const refusedKey = (code?: string): string => (code && ["person_quota_reached", "agent_retired", "agent_not_usable"].includes(code) ? `m365.pane.refused.${code}` : "m365.pane.refused.other");

/** A trace link only ever points at our own app (the server builds it; a pane never follows another address). */
export function safeTraceUrl(u: string | undefined, appOrigin: string): string | null {
  if (!u) return null;
  try { const x = new URL(u); return x.origin === appOrigin ? x.toString() : null; } catch { return null; }
}

export interface SheetPlan { name: string; values: (string | number | boolean)[][]; rows: number; cols: number; notes: string }

/** The cells to write into a NEW sheet: a rectangle (short rows are padded), formulas kept as text starting with "=". */
export function sheetPlan(a: Answer): SheetPlan | null {
  const cells = a.structured?.cells;
  if (!Array.isArray(cells) || cells.length === 0) return null;
  const cols = Math.max(...cells.map((r) => (Array.isArray(r) ? r.length : 0)), 0);
  if (cols === 0) return null;
  const values = cells.slice(0, 500).map((r) => {
    const row = Array.isArray(r) ? r : [];
    return Array.from({ length: cols }, (_, j) => {
      const v = row[j];
      return typeof v === "number" || typeof v === "boolean" ? v : v == null ? "" : String(v);
    });
  });
  return { name: a.structured?.title || "mymlflow Office", values, rows: values.length, cols, notes: a.structured?.notes ?? "" };
}

/** A sheet name that Excel accepts and that is not taken: no \ / ? * [ ] :, at most 31 characters, "(2)" when it exists. */
export function uniqueSheetName(base: string, existing: string[]): string {
  const clean = (base.replace(/[\\/?*[\]:]/g, " ").replace(/\s+/g, " ").trim() || "mymlflow Office").slice(0, 31);
  const taken = new Set(existing.map((n) => n.toLowerCase()));
  if (!taken.has(clean.toLowerCase())) return clean;
  for (let i = 2; i < 1000; i++) {
    const suffix = ` (${i})`;
    const cand = clean.slice(0, 31 - suffix.length) + suffix;
    if (!taken.has(cand.toLowerCase())) return cand;
  }
  return clean.slice(0, 25) + Date.now().toString().slice(-6);
}

/** A selected range as CSV for the request (quotes doubled; formulas are sent as their text so the agent can explain them). */
export function rangeToCsv(values: unknown[][], maxChars: number = LIMITS.sheet): { csv: string; truncated: boolean } {
  const cell = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  let out = "";
  for (const row of values) {
    const line = row.map(cell).join(",") + "\n";
    if ([...out].length + [...line].length > maxChars) return { csv: out, truncated: true };
    out += line;
  }
  return { csv: out, truncated: false };
}

export interface SlidePlan { title: string; body: string; notes: string }

export function slidesPlan(a: Answer): { title: string; slides: SlidePlan[] } | null {
  const s = a.structured?.slides;
  if (!Array.isArray(s) || s.length === 0) return null;
  return { title: a.structured?.title ?? "", slides: s.slice(0, 40).map((x) => ({ title: String(x.title ?? ""), body: (Array.isArray(x.bullets) ? x.bullets : []).map((b) => String(b)).join("\n"), notes: String(x.notes ?? "") })) };
}

/** The layout of the OPEN presentation to use for content slides: the company's own template decides how they look. */
export function pickLayout(layouts: { id: string; name: string }[]): string | null {
  if (layouts.length === 0) return null;
  const by = (re: RegExp) => layouts.find((l) => re.test(l.name));
  return (by(/t[ií]tulo y (objeto|contenido)|title and content|t[ií]tulo e conte[uú]do/i) ?? by(/content|contenido|conte[uú]do|objeto/i) ?? layouts[1] ?? layouts[0]).id;
}

/** The text that goes into an Outlook draft: what the agent wrote, nothing added, with the code fences removed. */
export function draftText(answer: string): string {
  return answer.replace(/^```[a-z]*\n?|\n?```$/g, "").trim();
}

// ---------------------------------------------------------------- waiting for an agent

export interface PollOpts { first: Answer; fetchOnce: () => Promise<Answer>; sleep: (ms: number) => Promise<void>; now: () => number; maxMs?: number; stepMs?: number; onTick?: () => void }

/** The server waits up to 25 s; an agent that takes longer is polled here (every few seconds, up to 4 minutes). */
export async function waitForAnswer(o: PollOpts): Promise<Answer> {
  let a = o.first;
  const start = o.now(), max = o.maxMs ?? 240_000, step = o.stepMs ?? 3_000;
  while (a.status === "accepted" && o.now() - start < max) {
    o.onTick?.();
    await o.sleep(step);
    a = await o.fetchOnce();
  }
  return a;
}

// ---------------------------------------------------------------- errors

/** API code (or status) -> i18n key. The pane never shows a code, a status or the raw text of a failure. */
export function addinErrorKey(status: number, code?: string): string {
  switch (code) {
    case "m365_unauthorized": return "m365.err.signin";
    case "m365_not_connected": return "m365.err.off";
    case "m365_no_account": return "m365.err.noAccount";
    case "m365_other_company": return "m365.err.otherCompany";
    default:
  }
  if (status === 401) return "m365.err.signin";
  return "m365.err.generic";
}

/** Office SSO error codes that mean "use the sign-in dialog instead" (the person cannot or did not consent, or SSO is not set up). */
export function ssoNeedsFallback(code: number | undefined): boolean {
  return code === undefined || [13001, 13002, 13003, 13005, 13006, 13007, 13008, 13009, 13010, 13012, 13013, 50001].includes(code);
}

/** Office's display language -> the languages of the app. */
export function paneLocale(office: string | undefined, fromServer?: string): "es" | "en" | "pt" {
  if (fromServer === "es" || fromServer === "en" || fromServer === "pt") return fromServer;
  const l = (office ?? "es").toLowerCase();
  return l.startsWith("pt") ? "pt" : l.startsWith("en") ? "en" : "es";
}

/** Base64 of bytes without the stack limits of String.fromCharCode(...bytes). */
export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
