/** Pure logic of identity, session trace and SLO screens (tests: observabilityLogic.test.mjs).
 *  Contracts: backend/internal/api/agent_identity.go, session_trace.go and observability.go. The server decides who sees what;
 *  these helpers only turn its answer into words and numbers. */

export type SloStatus = "ok" | "at_risk" | "burned" | "no_data" | "no_target";

/** The key of the sentence that names a status of an objective. */
export function sloStatusKey(status: string): string {
  switch (status) {
    case "ok": case "at_risk": case "burned": case "no_data": case "no_target": return `obs.status.${status}`;
    default: return "obs.status.no_data";
  }
}

/** Tone of a status for its badge: ok green, at risk amber, burned red, the rest neutral. */
export function sloTone(status: string): "good" | "warn" | "bad" | "neutral" {
  return status === "ok" ? "good" : status === "at_risk" ? "warn" : status === "burned" ? "bad" : "neutral";
}

/** 0.9934 -> "99.3 %"; a share of tasks, one decimal. */
export function pct(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return "-";
  return `${(x * 100).toFixed(1)} %`;
}

/** The share of the error budget spent as a whole percentage, capped at 999 so a screen never overflows. */
export function budgetPct(consumed: number | null | undefined): number {
  if (consumed == null || !Number.isFinite(consumed) || consumed < 0) return 0;
  return Math.min(999, Math.round(consumed * 100));
}

/** Milliseconds in the unit a person reads: 850 ms, 2.4 s, 3 min, 1.5 h. */
export function fmtMs(ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return "-";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = s / 60;
  if (m < 60) return `${Math.round(m)} min`;
  return `${(m / 60).toFixed(1)} h`;
}

export function usd(x: number | null | undefined): string {
  if (x == null || !Number.isFinite(x)) return "-";
  return x < 1 ? `$${x.toFixed(3)}` : `$${x.toFixed(2)}`;
}

const ERROR_KEYS = ["timeout", "rate_limit", "budget", "policy", "tool", "model", "other"];

/** The key of the sentence that names an error category (anything unknown reads as "other"). */
export function errorCategoryKey(cat: string): string {
  return `obs.err.${ERROR_KEYS.includes(cat) ? cat : "other"}`;
}

/** The categories of one row, the most frequent first, without the empty ones. */
export function topErrors(errors: Record<string, number> | null | undefined): { category: string; count: number }[] {
  return Object.entries(errors ?? {})
    .filter(([, n]) => n > 0)
    .map(([category, count]) => ({ category, count }))
    .sort((a, b) => b.count - a.count || a.category.localeCompare(b.category));
}

/** Rows that need a look first: burned, then at risk, then by how much of the budget is gone. */
export function sortRows<T extends { status: string; budget_consumed: number; name: string }>(rows: T[]): T[] {
  const rank = (s: string) => (s === "burned" ? 0 : s === "at_risk" ? 1 : 2);
  return [...rows].sort((a, b) => rank(a.status) - rank(b.status) || b.budget_consumed - a.budget_consumed || a.name.localeCompare(b.name));
}

/** The text of an objective for an input: "99" -> 99, out of range or not a number -> null. */
export function parseTargetPct(raw: string): number | null {
  const n = Number(String(raw).replace(",", ".").trim());
  return Number.isFinite(n) && n > 0 && n < 100 ? n : null;
}

/** The key of the sentence that names a step of the session trace. */
export function stepKey(kind: string): string {
  switch (kind) {
    case "request": case "route": case "model_call": case "tool_call": case "approval": case "handoff": case "deliverable": return `trace.step.${kind}`;
    default: return "trace.step.other";
  }
}

/** A tool step of the trace in words («Guardó un archivo»), never `fs · write`: toolstep.<tool>.<action> in the language
 * of the person, then the tool alone, then a neutral sentence. The codes stay out of the screen. */
export function toolStepLabel(tool: string | undefined, action: string | undefined, lookup: (key: string) => string | undefined): string {
  const flat = (x: string | undefined) => String(x ?? "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  const t = flat(tool), a = flat(action);
  for (const k of [t && a ? `toolstep.${t}.${a}` : "", t ? `toolstep.${t}` : ""]) {
    const v = k ? lookup(k) : undefined;
    if (v) return v;
  }
  return lookup("toolstep.unknown") ?? "";
}

/** Which version of the agent answered a step ("" when the record does not say): shown as «versión n». */
export function versionNote(v: number | undefined): number | null {
  return typeof v === "number" && Number.isInteger(v) && v > 0 ? v : null;
}

/** The key of the sentence that says why somebody can read a trace. */
export function accessKey(access: string): string {
  return access === "own" || access === "leader" || access === "compliance" ? `trace.access.${access}` : "trace.access.other";
}

/** The key that names the state of an agent's identity card. */
export function identityStateKey(state: string): string {
  return state === "active" || state === "paused" || state === "revoked" || state === "killed" || state === "retired" ? `ident.state.${state}` : "ident.state.unknown";
}

/** Only the first characters of a fingerprint are shown, in groups of four. */
export function shortFingerprint(fp: string | null | undefined): string {
  const s = String(fp ?? "").replace(/[^0-9a-fA-F]/g, "").slice(0, 16);
  return s.replace(/(.{4})/g, "$1 ").trim();
}
