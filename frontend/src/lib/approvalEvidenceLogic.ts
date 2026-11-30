/** Pure helpers of the approval card evidence: recipient history and the e-mail draft diff. No React, no network. */

/** One address of the outgoing message and what the person already approved to it (computed by the server). */
export interface RecipientHistoryEntry { address: string; approved_count: number; last_at: string | null }

/** Reads context.recipient_history defensively (older servers send nothing). */
export function recipientHistoryOf(context: { [k: string]: unknown } | undefined | null): RecipientHistoryEntry[] {
  const raw = context?.recipient_history;
  if (!Array.isArray(raw)) return [];
  const out: RecipientHistoryEntry[] = [];
  for (const r of raw) {
    if (!r || typeof r !== "object") continue;
    const o = r as Record<string, unknown>;
    if (typeof o.address !== "string" || !o.address) continue;
    const n = Number(o.approved_count);
    out.push({ address: o.address, approved_count: Number.isFinite(n) && n > 0 ? Math.floor(n) : 0, last_at: typeof o.last_at === "string" ? o.last_at : null });
  }
  return out;
}

/** i18n key + variables of the "when" part ("today", "1 day ago", "N days ago"); "" when there is no date. */
export function agoOf(lastAt: string | null, now: number): { key: string; vars: Record<string, number> } | null {
  if (!lastAt) return null;
  const ts = Date.parse(lastAt);
  if (!Number.isFinite(ts)) return null;
  const days = Math.max(0, Math.floor((now - ts) / 86_400_000));
  if (days === 0) return { key: "appr.hist.ago.today", vars: {} };
  if (days === 1) return { key: "appr.hist.ago.day", vars: {} };
  return { key: "appr.hist.ago.days", vars: { d: days } };
}

export interface HistoryLine {
  /** "new" = first time this address is written to (a caution signal), "known" = approved before. */
  tone: "new" | "known";
  key: string;
  vars: Record<string, number | string>;
  ago: { key: string; vars: Record<string, number> } | null;
}

/** The line of one address: first time (caution) or "you already approved N sends ... (last X ago)". */
export function historyLine(e: RecipientHistoryEntry, now: number): HistoryLine {
  if (e.approved_count <= 0) return { tone: "new", key: "appr.hist.first", vars: { address: e.address }, ago: null };
  return { tone: "known", key: e.approved_count === 1 ? "appr.hist.one" : "appr.hist.many", vars: { address: e.address, n: e.approved_count }, ago: agoOf(e.last_at, now) };
}

/** True when any address is new: the card styles the block as a caution. */
export function hasNewRecipient(h: RecipientHistoryEntry[]): boolean {
  return h.some((e) => e.approved_count <= 0);
}

export type DiffOp = "eq" | "add" | "del";
export interface DiffPart { op: DiffOp; text: string }

const MAX_CELLS = 4_000_000; // beyond this a text is shown as one removal plus one addition (no quadratic blow-up)

function tokens(s: string): string[] { return s.match(/\s+|[^\s]+/g) ?? []; }

/** Word diff of two texts (whitespace kept as tokens, so joining the eq+add parts gives back `next` and the eq+del parts `prev`). */
export function wordDiff(prev: string, next: string): DiffPart[] {
  if (prev === next) return prev ? [{ op: "eq", text: prev }] : [];
  const a = tokens(prev), b = tokens(next);
  // trim the common prefix and suffix first: most edits touch a small part
  let s = 0;
  while (s < a.length && s < b.length && a[s] === b[s]) s++;
  let ea = a.length, eb = b.length;
  while (ea > s && eb > s && a[ea - 1] === b[eb - 1]) { ea--; eb--; }
  const parts: DiffPart[] = [];
  const push = (op: DiffOp, text: string) => {
    if (!text) return;
    const last = parts[parts.length - 1];
    if (last && last.op === op) last.text += text; else parts.push({ op, text });
  };
  push("eq", a.slice(0, s).join(""));
  const m = ea - s, n = eb - s;
  if (m * n > MAX_CELLS) {
    push("del", a.slice(s, ea).join(""));
    push("add", b.slice(s, eb).join(""));
  } else if (m === 0 || n === 0) {
    push("del", a.slice(s, ea).join(""));
    push("add", b.slice(s, eb).join(""));
  } else {
    // longest common subsequence of the middle
    const w = n + 1;
    const dp = new Uint32Array((m + 1) * w);
    for (let i = m - 1; i >= 0; i--) {
      for (let j = n - 1; j >= 0; j--) {
        dp[i * w + j] = a[s + i] === b[s + j] ? dp[(i + 1) * w + j + 1] + 1 : Math.max(dp[(i + 1) * w + j], dp[i * w + j + 1]);
      }
    }
    let i = 0, j = 0;
    while (i < m && j < n) {
      if (a[s + i] === b[s + j]) { push("eq", a[s + i]); i++; j++; }
      else if (dp[(i + 1) * w + j] >= dp[i * w + j + 1]) { push("del", a[s + i]); i++; }
      else { push("add", b[s + j]); j++; }
    }
    while (i < m) push("del", a[s + i++]);
    while (j < n) push("add", b[s + j++]);
  }
  push("eq", a.slice(ea).join(""));
  return parts;
}

export interface DraftText { to: string; subject: string; body: string }
export type DraftField = keyof DraftText;

/** Per field: whether it changed and its diff parts, in display order. */
export function draftDiff(original: DraftText, current: DraftText): { field: DraftField; parts: DiffPart[] }[] {
  const out: { field: DraftField; parts: DiffPart[] }[] = [];
  for (const field of ["to", "subject", "body"] as const) {
    if (norm(original[field]) === norm(current[field])) continue;
    out.push({ field, parts: wordDiff(original[field], current[field]) });
  }
  return out;
}

function norm(s: string): string { return s.replace(/\s+/g, " ").trim(); }
