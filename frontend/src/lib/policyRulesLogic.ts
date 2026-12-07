/** Pure logic of the company-rules form (Administration > Policies): draft <-> server shape, validation and the plain-language preview.
 * Contract: PUT /policy/rules replaces `governance` as a whole, so everything the form does not edit is carried over untouched. */

export type ApproverRole = "admin" | "owner";
export const APPROVER_ROLES: ApproverRole[] = ["admin", "owner"];

export interface AmountTier { amount_above: number; role: string; action?: string }
export interface Governance {
  deny_actions?: string[]; new_recipient_requires_approval?: boolean; known_domains?: string[]; known_contacts?: string[];
  approval_categories?: string[]; amount_tiers?: AmountTier[]; action_roles?: { action: string; role: string }[];
  dual_approval?: { actions?: string[]; amount_above?: number; high_risk?: boolean } | null;
  limits?: unknown[]; forbid_self_approval?: boolean;
}
export interface RulesView { approval_amount_usd: number; always_approve: string[]; governance: Governance; enforced: boolean; baseline: string[] }

export interface TierDraft { amount: string; role: string }
export interface RulesDraft {
  threshold: string;
  tiers: TierDraft[];
  dualOn: boolean; dualAmount: string; dualHighRisk: boolean;
  newRecipient: boolean;
  noSelfApproval: boolean;
}

const str = (n: number) => (n ? String(n) : "");

export function toDraft(v: RulesView): RulesDraft {
  const g = v.governance ?? {};
  const d = g.dual_approval;
  return {
    threshold: v.approval_amount_usd > 0 ? String(v.approval_amount_usd) : "",
    // only the tiers that apply to every action are edited here; tiers scoped to one action are kept as they are
    tiers: (g.amount_tiers ?? []).filter((t) => !t.action).map((t) => ({ amount: String(t.amount_above), role: t.role })),
    dualOn: !!d, dualAmount: str(d?.amount_above ?? 0), dualHighRisk: !!d?.high_risk,
    newRecipient: !!g.new_recipient_requires_approval,
    noSelfApproval: !!g.forbid_self_approval,
  };
}

/** Parses a typed amount: digits with at most one dot or comma and two decimals. Empty or invalid gives NaN. */
export function parseAmount(s: string): number {
  const x = s.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(x)) return NaN;
  return Number(x);
}

export type RuleIssue = { key: string; vars?: Record<string, string | number>; field: string };

const optAmount = (s: string) => (s.trim() === "" ? 0 : parseAmount(s));

export function validate(d: RulesDraft, base?: RulesView): RuleIssue[] {
  const out: RuleIssue[] = [];
  if (d.threshold.trim() !== "" && !(parseAmount(d.threshold) >= 0)) out.push({ key: "adm.rules.err.threshold", field: "threshold" });
  let prev = -1, prevRank = 0;
  d.tiers.forEach((t, i) => {
    const n = parseAmount(t.amount);
    const f = `tier${i}`;
    if (!(n > 0)) { out.push({ key: "adm.rules.err.tierAmount", vars: { n: i + 1 }, field: f }); return; }
    if (!APPROVER_ROLES.includes(t.role as ApproverRole)) { out.push({ key: "adm.rules.err.tierRole", vars: { n: i + 1 }, field: f }); return; }
    if (n <= prev) out.push({ key: "adm.rules.err.tierOrder", vars: { n: i + 1 }, field: f });
    else {
      const rank = t.role === "owner" ? 2 : 1;
      if (rank < prevRank) out.push({ key: "adm.rules.err.tierRoleDown", vars: { n: i + 1 }, field: f });
      prevRank = Math.max(prevRank, rank);
    }
    prev = Math.max(prev, n);
  });
  if (d.dualOn) {
    const hasActions = (base?.governance?.dual_approval?.actions?.length ?? 0) > 0;
    const amt = optAmount(d.dualAmount);
    if (Number.isNaN(amt)) out.push({ key: "adm.rules.err.dualAmount", field: "dual" });
    else if (amt === 0 && !d.dualHighRisk && !hasActions) out.push({ key: "adm.rules.err.dualEmpty", field: "dual" });
  }
  return out;
}

/** The body for PUT /policy/rules: the edited fields over what the server already holds. */
export function toBody(d: RulesDraft, base: RulesView): { approval_amount_usd: number; governance: Governance } {
  const g: Governance = { ...(base.governance ?? {}) };
  const scoped = (g.amount_tiers ?? []).filter((t) => t.action);
  const edited = d.tiers.map((t) => ({ amount_above: parseAmount(t.amount), role: t.role }));
  g.amount_tiers = [...edited, ...scoped];
  if (!g.amount_tiers.length) delete g.amount_tiers;
  if (d.dualOn) {
    const prev = base.governance?.dual_approval ?? {};
    g.dual_approval = { ...prev, amount_above: optAmount(d.dualAmount) || undefined, high_risk: d.dualHighRisk || undefined };
  } else delete g.dual_approval;
  if (d.newRecipient) g.new_recipient_requires_approval = true; else delete g.new_recipient_requires_approval;
  if (d.noSelfApproval) g.forbid_self_approval = true; else delete g.forbid_self_approval;
  return { approval_amount_usd: optAmount(d.threshold), governance: g };
}

export interface PreviewLine { key: string; vars?: Record<string, string | number> }

const LOCALE_TAG: Record<string, string> = { es: "es-ES", en: "en-US", pt: "pt-BR" };
/** An amount as the person reads numbers in their language («5.000» in Spanish, «5,000» in English). */
export function fmtAmount(n: number, locale = "es"): string { return n.toLocaleString(LOCALE_TAG[locale] ?? "es-ES", { maximumFractionDigits: 2, useGrouping: "always" } as Intl.NumberFormatOptions); }

/** The resulting rules as sentences (keys + variables; the screen translates). Only valid parts are described. */
export function preview(d: RulesDraft, base?: RulesView, locale = "es"): PreviewLine[] {
  const fmt = (n: number) => fmtAmount(n, locale);
  const out: PreviewLine[] = [];
  const th = optAmount(d.threshold);
  if (th > 0) out.push({ key: "adm.rules.pv.threshold", vars: { amount: fmt(th) } });
  else out.push({ key: "adm.rules.pv.noThreshold" });
  const tiers = d.tiers.map((t) => ({ n: parseAmount(t.amount), role: t.role })).filter((t) => t.n > 0 && APPROVER_ROLES.includes(t.role as ApproverRole)).sort((a, b) => a.n - b.n);
  for (const t of tiers) out.push({ key: t.role === "owner" ? "adm.rules.pv.tierOwner" : "adm.rules.pv.tierAdmin", vars: { amount: fmt(t.n) } });
  if (d.dualOn) {
    const amt = optAmount(d.dualAmount);
    if (amt > 0) out.push({ key: "adm.rules.pv.dualAmount", vars: { amount: fmt(amt) } });
    if (d.dualHighRisk) out.push({ key: "adm.rules.pv.dualRisk" });
    if ((base?.governance?.dual_approval?.actions?.length ?? 0) > 0) out.push({ key: "adm.rules.pv.dualActions" });
  }
  if (d.newRecipient) out.push({ key: "adm.rules.pv.newRecipient" });
  if (d.noSelfApproval) out.push({ key: "adm.rules.pv.noSelf" });
  const g = base?.governance;
  const extra = (g?.deny_actions?.length ?? 0) + (g?.limits?.length ?? 0) + (g?.action_roles?.length ?? 0) + (g?.approval_categories?.length ?? 0)
    + (g?.amount_tiers ?? []).filter((t) => t.action).length + (base?.always_approve?.length ?? 0);
  if (extra > 0) out.push({ key: "adm.rules.pv.extra", vars: { n: extra } });
  return out;
}

export const isDirty = (a: RulesDraft, b: RulesDraft) => JSON.stringify(a) !== JSON.stringify(b);

/** A sensible next tier when "add" is pressed: double the last amount (1000 when there is none). */
export function nextTier(d: RulesDraft): TierDraft {
  const last = Math.max(0, ...d.tiers.map((t) => parseAmount(t.amount) || 0), parseAmount(d.threshold) || 0);
  return { amount: String(last > 0 ? last * 2 : 1000), role: "admin" };
}
