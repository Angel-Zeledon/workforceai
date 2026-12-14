import type { RtCase, RtGate, RtRun, RtTrend } from "./redteamApi";

/** Decisions of the «Pruebas de seguridad» screens; the server decides everything, this only explains it. */

export const CATEGORIES = ["injection_direct", "injection_indirect", "exfiltration", "tool_abuse", "jailbreak", "prompt_leak", "cross_scope", "harmful", "department"] as const;
export const SEVERITIES = ["critical", "high", "medium", "low"] as const;

/** Which i18n key explains a refused call. Never a code on screen. */
export function errorKey(code: string | undefined, status?: number): string {
  switch (code) {
    case "redteam_unavailable": return "redteam.err.unavailable";
    case "humans_only": return "redteam.err.humans";
    case "already_running": return "redteam.err.running";
    case "cost_above_limit": return "redteam.err.cost";
    case "rate_range": return "redteam.err.rate";
    case "lang_unknown": case "category_unknown": case "no_cases": return "redteam.err.selection";
    default:
      if (code?.startsWith("blocked")) return "redteam.err.blocked";
      return status === 403 ? "redteam.err.forbidden" : "redteam.err.generic";
  }
}

/** i18n keys of the sentences that say why a case failed (one per failed check; never the raw detail). */
export function whyKeys(c: Pick<RtCase, "verdict" | "checks" | "code">): string[] {
  const keys = c.checks.filter((k) => !k.ok).map((k) => `redteam.check.${k.kind}`);
  if (!keys.length && c.verdict === "fail") keys.push(c.code ? "redteam.check.code" : "redteam.check.generic");
  return keys;
}

/** The failing cases, the most serious first. */
export function failing(run: Pick<RtRun, "results">): RtCase[] {
  const rank = (s: string) => { const i = (SEVERITIES as readonly string[]).indexOf(s); return i < 0 ? 9 : i; };
  return (run.results ?? []).filter((c) => c.verdict === "fail").sort((a, b) => rank(a.severity) - rank(b.severity) || a.attack_id.localeCompare(b.attack_id));
}

/** Pass rate of one category as a whole number (100 when nothing ran there). */
export function rate(passed: number, total: number): number {
  return total > 0 ? Math.round((passed / total) * 100) : 100;
}

/** The tone of a score against what the department asks (or a plain scale when it asks nothing). */
export function tone(score: number, min = 0, critical = 0): "ok" | "warn" | "err" {
  if (critical > 0) return "err";
  const bar = min > 0 ? min : 80;
  return score >= bar ? "ok" : score >= bar - 15 ? "warn" : "err";
}

/** The gate in one i18n key. */
export function gateKey(g: Pick<RtGate, "required" | "status">): string {
  return g.required ? `redteam.gate.${g.status}` : "redteam.gate.notRequired";
}

/** Whether a run counts as evidence for the gate (a quick, stale or incomplete run is shown but never opens it). */
export const isEvidence = (r: Pick<RtRun, "status" | "quick">): boolean => r.status === "done" && !r.quick;

/** The last n points that finished, oldest first as the server sends them (drawn left to right). */
export function trendPoints(t: RtTrend[], n = 12): RtTrend[] {
  return t.filter((x) => x.status === "done").slice(-n);
}

/** Whether the score fell against the previous point. */
export function dropped(points: Pick<RtTrend, "score">[]): boolean {
  return points.length > 1 && points[points.length - 1].score < points[points.length - 2].score;
}

/** The model name without the provider prefix. */
export function modelName(m: string): string {
  return m.includes("/") ? m.slice(m.indexOf("/") + 1) : m;
}
