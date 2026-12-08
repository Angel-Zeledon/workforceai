/** Own values and department rules (spec 2026-12-07, P5 and P6). Pure (no React): the screens render what these functions
 *  decide, the server decides what is allowed. `t` is the translator. */

export type T = (key: string, params?: Record<string, string | number>) => string;

/** What a change of a position or a department does to its agents (backend/internal/overrides, `Summarize`). */
export interface AgentImpact {
  changing: { agent_id: string; name: string; setting: string; from: string; to: string; reason?: string }[];
  kept: { agent_id: string; name: string; setting: string; reason: string }[];
  agents_changing: number;
  agents_kept: number;
}

export const EMPTY_IMPACT: AgentImpact = { changing: [], kept: [], agents_changing: 0, agents_kept: 0 };

/** Tolerant reading of the server's answer (an older server sends none). */
export function readImpact(x: unknown): AgentImpact {
  const v = x as Partial<AgentImpact> | null | undefined;
  if (!v || typeof v !== "object") return EMPTY_IMPACT;
  return {
    changing: Array.isArray(v.changing) ? v.changing : [],
    kept: Array.isArray(v.kept) ? v.kept : [],
    agents_changing: Number(v.agents_changing) || 0,
    agents_kept: Number(v.agents_kept) || 0,
  };
}

/** True when there is something to tell the person before saving. */
export function hasAgentImpact(i: AgentImpact): boolean {
  return i.agents_changing > 0 || i.agents_kept > 0;
}

/** «3 agentes cambian, 1 tiene un valor propio y no cambia». */
export function impactSentence(i: AgentImpact, t: T): string {
  const parts: string[] = [];
  if (i.agents_changing > 0) parts.push(t(i.agents_changing === 1 ? "override.impact.changing.one" : "override.impact.changing", { n: i.agents_changing }));
  if (i.agents_kept > 0) parts.push(t(i.agents_kept === 1 ? "override.impact.kept.one" : "override.impact.kept", { n: i.agents_kept }));
  if (parts.length === 0) return t("override.impact.none");
  return parts.join(t("override.impact.join"));
}

/** The label of the setting an impact line is about. */
export function settingLabelKey(setting: string): string {
  switch (setting) {
    case "autonomy_level": return "override.setting.level";
    case "tone": return "override.setting.tone";
    case "spend_cap": return "override.setting.spend";
    case "nothing_leaves": return "override.setting.leaves";
    default: return "override.setting.other";
  }
}

/** «Volver al valor del puesto»: where the own value goes back to. */
export function resetLabelKey(resetTo: string | undefined): string {
  switch (resetTo) {
    case "puesto": case "departamento": case "empresa": case "especialidad": return `override.reset.${resetTo}`;
    default: return "override.reset.puesto";
  }
}

/** Ordered autonomy levels of the department rules, from the strictest to the freest. */
export const RULE_LEVELS = ["suggest", "approve_each", "rules", "autonomous"] as const;
export type RuleLevel = (typeof RULE_LEVELS)[number];

export function levelRank(l: string): number {
  const i = (RULE_LEVELS as readonly string[]).indexOf(l);
  return i < 0 ? 0 : i + 1;
}

export interface Rules { default_level: string; spend_cap_usd: number; nothing_leaves: boolean }

/** What the leader of a department may do: tighten, never loosen. `company` is the company's own default level ("" = none). */
export function loosens(cur: Rules, next: Rules, company = ""): boolean {
  const bound = cur.default_level || company;
  if (cur.default_level && !next.default_level) return true;
  if (next.default_level !== cur.default_level && bound && levelRank(next.default_level) > levelRank(bound)) return true;
  if (next.spend_cap_usd !== cur.spend_cap_usd && cur.spend_cap_usd > 0 && (next.spend_cap_usd === 0 || next.spend_cap_usd > cur.spend_cap_usd)) return true;
  return cur.nothing_leaves && !next.nothing_leaves;
}

/** The levels a person may pick for the department: a leader nothing above the bound. */
export function allowedLevels(lowerOnly: boolean, cur: string, company: string): string[] {
  const bound = cur || company;
  if (!lowerOnly || !bound) return [...RULE_LEVELS];
  return RULE_LEVELS.filter((l) => levelRank(l) <= levelRank(bound));
}

/** Parses the cap box ("25", "25,5"); empty = 0 (none); NaN when it is not an amount. */
export function parseRuleCap(raw: string): number {
  const v = raw.trim().replace(",", ".");
  if (v === "") return 0;
  return /^\d+(\.\d{1,2})?$/.test(v) ? Number(v) : NaN;
}

export function sameRules(a: Rules, b: Rules): boolean {
  return a.default_level === b.default_level && a.spend_cap_usd === b.spend_cap_usd && a.nothing_leaves === b.nothing_leaves;
}

/** The key of the sentence for a refused call of the rules or of «Volver»; "" = not one of ours (use the central translator). */
export function ruleErrorKey(code: string | undefined): string {
  switch (code) {
    case "limits_only_down": case "default_level_invalid": case "spend_cap_invalid": case "forbidden": case "not_found": case "no_inherited_value":
      return `override.err.${code}`;
    default: return "";
  }
}
