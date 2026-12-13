/** Pure logic of the company-rules form (Administration > Policies): draft <-> server shape, validation and the plain-language preview.
 * Contract: PUT /policy/rules replaces `governance` as a whole, so everything the form does not edit is carried over untouched.
 *
 * Who approves is a BUSINESS approver (a delegation-of-authority matrix), never a platform role: the budget owner of the
 * agent's department, its leader, the leader of the department above, one person, one position, or the direction. */


export type ApproverKind = "budget_owner" | "dept_lead" | "parent_lead" | "person" | "position" | "direction";
export const APPROVER_KINDS: ApproverKind[] = ["budget_owner", "dept_lead", "parent_lead", "person", "position", "direction"];
/** Commitments the policy already tells apart in an action (payment, contract, external send, personal data). "" = any. */
export const COMMITMENTS = ["payment", "contract", "external_send", "personal_data"] as const;
export const MAX_DEADLINE_HOURS = 240;
export const DEFAULT_DEADLINE_HOURS = 24;

export interface Approver { kind?: ApproverKind; ref?: string }
export interface AmountTier {
  amount_above: number; role?: string; approver?: Approver; currency?: string; commitment?: string; action?: string; deadline_hours?: number;
}
/** Discount (% of the list price) above which a more senior approver is needed; margin under which it is too. */
export interface DiscountTier { discount_above: number; approver?: Approver }
export interface PricingRules { off?: boolean; discount_tiers?: DiscountTier[]; min_margin_pct?: number; margin_approver?: Approver }
/** What happens when a person's earlier work is incompatible with the approval they are asked for. */
export type SoDMode = "block" | "second_approver" | "off";
export const SOD_MODES: SoDMode[] = ["block", "second_approver", "off"];
export interface Governance {
  pricing?: PricingRules; segregation?: { mode?: SoDMode };
  deny_actions?: string[]; new_recipient_requires_approval?: boolean; known_domains?: string[]; known_contacts?: string[];
  approval_categories?: string[]; amount_tiers?: AmountTier[]; action_roles?: { action: string; role?: string; approver?: Approver }[];
  dual_approval?: { actions?: string[]; amount_above?: number; high_risk?: boolean } | null;
  limits?: unknown[]; forbid_self_approval?: boolean;
  /** The direction turned «el que pide no aprueba» off. Absent = it is on (the default for every company). */
  allow_self_approval?: boolean;
  currency?: string; deadline_hours?: number;
  /** RBAC + ABAC rules (accessRulesLogic.ts): who asks, where, about what; deny overrides. */
  access_rules?: AccessRule[];
}
export interface RulesView { approval_amount_usd: number; always_approve: string[]; governance: Governance; enforced: boolean; baseline: string[] }

export interface TierDraft {
  amount: string;
  /** Who approves. "" = not chosen yet (invalid). A rule written before the matrix with a role means the direction. */
  kind: ApproverKind | "";
  /** The person (user id) or the position (id) when kind asks for one. */
  ref: string;
  /** "" = the company's currency. */
  currency: string;
  /** "" = any kind of commitment. */
  commitment: string;
  /** Business hours this approver has before it goes up one level; "" = the company's. */
  hours: string;
  /** The platform role an old rule carried (admin or owner): kept as it was so the rule keeps its strictness. */
  role: string;
}
export interface DiscountDraft { pct: string; kind: ApproverKind | ""; ref: string }
/** The tiers that apply when the company set none (the server uses the same ones). */
export const DEFAULT_DISCOUNT_TIERS: DiscountDraft[] = [
  { pct: "10", kind: "dept_lead", ref: "" }, { pct: "20", kind: "budget_owner", ref: "" }, { pct: "30", kind: "direction", ref: "" },
];
export const DEFAULT_MIN_MARGIN = 10;
export interface RulesDraft {
  /** Discount tiers (percent) and the minimum margin; "" margin = the default. */
  discounts: DiscountDraft[]; minMargin: string; pricingOff: boolean;
  sod: SoDMode;
  threshold: string;
  tiers: TierDraft[];
  dualOn: boolean; dualAmount: string; dualHighRisk: boolean;
  newRecipient: boolean;
  /** «Quien pide también puede aprobar»: off for every company unless the direction turns it on. */
  selfOk: boolean;
  currency: string;
  hours: string;
  /** Access rules (RBAC + ABAC). */
  access: AccessDraft[];
}

const str = (n: number) => (n ? String(n) : "");

export function toDraft(v: RulesView): RulesDraft {
  const g = v.governance ?? {};
  const d = g.dual_approval;
  const pr = g.pricing;
  return {
    discounts: pr?.discount_tiers?.length
      ? pr.discount_tiers.map((x) => ({ pct: String(x.discount_above), kind: (x.approver?.kind ?? "") as ApproverKind | "", ref: x.approver?.ref ?? "" }))
      : DEFAULT_DISCOUNT_TIERS.map((x) => ({ ...x })),
    minMargin: pr?.min_margin_pct !== undefined ? String(pr.min_margin_pct) : "", pricingOff: !!pr?.off,
    sod: g.segregation?.mode ?? "block",
    threshold: v.approval_amount_usd > 0 ? String(v.approval_amount_usd) : "",
    // only the tiers that apply to every action are edited here; tiers scoped to one action are kept as they are
    tiers: (g.amount_tiers ?? []).filter((t) => !t.action).map((t) => ({
      amount: String(t.amount_above),
      kind: (t.approver?.kind ?? (t.role ? "direction" : "")) as ApproverKind | "",
      ref: t.approver?.ref ?? "", currency: t.currency ?? "", commitment: t.commitment ?? "", hours: str(t.deadline_hours ?? 0), role: t.role ?? "",
    })),
    dualOn: !!d, dualAmount: str(d?.amount_above ?? 0), dualHighRisk: !!d?.high_risk,
    newRecipient: !!g.new_recipient_requires_approval,
    selfOk: !!g.allow_self_approval,
    currency: g.currency ?? "", hours: str(g.deadline_hours ?? 0),
    access: (g.access_rules ?? []).map(toAccessDraft),
  };
}

/** Parses a typed amount: digits with at most one dot or comma and two decimals. Empty or invalid gives NaN. */
export function parseAmount(s: string): number {
  const x = s.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,2})?$/.test(x)) return NaN;
  return Number(x);
}

/** A typed number of hours: a whole number from 1 to 240; empty means "the default" (0); anything else is NaN. */
export function parseHours(s: string): number {
  const x = s.trim();
  if (x === "") return 0;
  if (!/^\d+$/.test(x)) return NaN;
  const n = Number(x);
  return n >= 1 && n <= MAX_DEADLINE_HOURS ? n : NaN;
}

/** A typed percentage: a number with at most one dot or comma. Empty gives NaN. */
export function parsePct(s: string): number {
  const x = s.trim().replace(",", ".");
  if (!/^-?\d+(\.\d{1,2})?$/.test(x)) return NaN;
  return Number(x);
}

export const validCurrency = (s: string) => s.trim() === "" || /^[A-Za-z]{3}$/.test(s.trim());

export type RuleIssue = { key: string; vars?: Record<string, string | number>; field: string };

const optAmount = (s: string) => (s.trim() === "" ? 0 : parseAmount(s));
const curOf = (t: TierDraft, org: string) => (t.currency.trim() || org.trim() || "USD").toUpperCase();

export function validate(d: RulesDraft, base?: RulesView): RuleIssue[] {
  const out: RuleIssue[] = [];
  if (d.threshold.trim() !== "" && !(parseAmount(d.threshold) >= 0)) out.push({ key: "adm.rules.err.threshold", field: "threshold" });
  if (!validCurrency(d.currency)) out.push({ key: "doa.err.currency", field: "currency" });
  if (Number.isNaN(parseHours(d.hours))) out.push({ key: "doa.err.hours", vars: { max: MAX_DEADLINE_HOURS }, field: "hours" });
  let lastPct = 0; // discount tiers go up, each between 0 and 100 (exclusive)
  d.discounts.forEach((t, i) => {
    const n = parsePct(t.pct);
    const f = `disc${i}`;
    if (!(n > 0 && n < 100)) { out.push({ key: "pricing.err.pct", vars: { n: i + 1 }, field: f }); return; }
    if (!t.kind || !APPROVER_KINDS.includes(t.kind) || ((t.kind === "person" || t.kind === "position") && !t.ref.trim())) { out.push({ key: "doa.err.approver", vars: { n: i + 1 }, field: f }); return; }
    if (n <= lastPct) out.push({ key: "pricing.err.order", vars: { n: i + 1 }, field: f });
    lastPct = Math.max(lastPct, n);
  });
  if (d.minMargin.trim() !== "") {
    const m = parsePct(d.minMargin);
    if (!(m >= -100 && m <= 100)) out.push({ key: "pricing.err.margin", field: "margin" });
  }
  const prev = new Map<string, number>(); // the last amount of each currency: tiers of one currency go up
  d.tiers.forEach((t, i) => {
    const n = parseAmount(t.amount);
    const f = `tier${i}`;
    if (!(n > 0)) { out.push({ key: "adm.rules.err.tierAmount", vars: { n: i + 1 }, field: f }); return; }
    if (!t.kind || !APPROVER_KINDS.includes(t.kind)) { out.push({ key: "doa.err.approver", vars: { n: i + 1 }, field: f }); return; }
    if ((t.kind === "person" || t.kind === "position") && !t.ref.trim()) { out.push({ key: t.kind === "person" ? "doa.err.person" : "doa.err.position", vars: { n: i + 1 }, field: f }); return; }
    if (!validCurrency(t.currency)) { out.push({ key: "doa.err.currency", field: f }); return; }
    if (Number.isNaN(parseHours(t.hours))) { out.push({ key: "doa.err.hours", vars: { max: MAX_DEADLINE_HOURS }, field: f }); return; }
    const cur = curOf(t, d.currency) + "|" + t.commitment;
    if (n <= (prev.get(cur) ?? -1)) out.push({ key: "adm.rules.err.tierOrder", vars: { n: i + 1 }, field: f });
    prev.set(cur, Math.max(prev.get(cur) ?? -1, n));
  });
  if (d.dualOn) {
    const hasActions = (base?.governance?.dual_approval?.actions?.length ?? 0) > 0;
    const amt = optAmount(d.dualAmount);
    if (Number.isNaN(amt)) out.push({ key: "adm.rules.err.dualAmount", field: "dual" });
    else if (amt === 0 && !d.dualHighRisk && !hasActions) out.push({ key: "adm.rules.err.dualEmpty", field: "dual" });
  }
  out.push(...validateAccess(d.access ?? []));
  return out;
}

/** The body for PUT /policy/rules: the edited fields over what the server already holds. */
export function toBody(d: RulesDraft, base: RulesView): { approval_amount_usd: number; governance: Governance } {
  const g: Governance = { ...(base.governance ?? {}) };
  const scoped = (g.amount_tiers ?? []).filter((t) => t.action);
  const edited: AmountTier[] = d.tiers.map((t) => {
    const x: AmountTier = { amount_above: parseAmount(t.amount), approver: t.kind === "person" || t.kind === "position" ? { kind: t.kind, ref: t.ref.trim() } : { kind: t.kind || undefined } };
    if (t.role) x.role = t.role;
    if (t.currency.trim()) x.currency = t.currency.trim().toUpperCase();
    if (t.commitment) x.commitment = t.commitment;
    const h = parseHours(t.hours);
    if (h > 0) x.deadline_hours = h;
    return x;
  });
  // discount and margin: only what differs from the defaults is stored (the margin approver is carried over untouched)
  const defaults = JSON.stringify(DEFAULT_DISCOUNT_TIERS.map((x) => [x.pct, x.kind, x.ref]));
  const custom = JSON.stringify(d.discounts.map((x) => [String(parsePct(x.pct)), x.kind, x.ref]));
  const pr: PricingRules = { ...(base.governance?.pricing ?? {}) };
  delete pr.off; delete pr.discount_tiers; delete pr.min_margin_pct;
  if (d.pricingOff) pr.off = true;
  if (custom !== defaults) pr.discount_tiers = d.discounts.map((x) => ({ discount_above: parsePct(x.pct), approver: x.kind === "person" || x.kind === "position" ? { kind: x.kind, ref: x.ref.trim() } : { kind: x.kind || undefined } }));
  if (d.minMargin.trim() !== "") pr.min_margin_pct = parsePct(d.minMargin);
  if (Object.keys(pr).length) g.pricing = pr; else delete g.pricing;
  if (d.sod !== "block") g.segregation = { ...(base.governance?.segregation ?? {}), mode: d.sod }; else delete g.segregation;
  g.amount_tiers = [...edited, ...scoped];
  if (!g.amount_tiers.length) delete g.amount_tiers;
  if (d.dualOn) {
    const prev = base.governance?.dual_approval ?? {};
    g.dual_approval = { ...prev, amount_above: optAmount(d.dualAmount) || undefined, high_risk: d.dualHighRisk || undefined };
  } else delete g.dual_approval;
  if (d.newRecipient) g.new_recipient_requires_approval = true; else delete g.new_recipient_requires_approval;
  delete g.forbid_self_approval; // legacy: «el que pide no aprueba» is on for everybody unless the direction allows it
  if (d.selfOk) g.allow_self_approval = true; else delete g.allow_self_approval;
  if (d.currency.trim()) g.currency = d.currency.trim().toUpperCase(); else delete g.currency;
  const h = parseHours(d.hours);
  if (h > 0) g.deadline_hours = h; else delete g.deadline_hours;
  if (d.access.length) g.access_rules = d.access.map(toAccessRule); else delete g.access_rules;
  return { approval_amount_usd: optAmount(d.threshold), governance: g };
}

export interface PreviewLine { key: string; vars?: Record<string, string | number> }

const LOCALE_TAG: Record<string, string> = { es: "es-ES", en: "en-US", pt: "pt-BR" };
/** An amount as the person reads numbers in their language («5.000» in Spanish, «5,000» in English). */
export function fmtAmount(n: number, locale = "es"): string { return n.toLocaleString(LOCALE_TAG[locale] ?? "es-ES", { maximumFractionDigits: 2, useGrouping: "always" } as Intl.NumberFormatOptions); }

/** The resulting rules as sentences (keys + variables; the screen translates). Only valid parts are described.
 * `names` turns a person or position reference into its name (the id when unknown). A tier line carries `kind` and `ref`:
 * the screen turns them into the `who` of its sentence (labels of the approver kinds). */
export function preview(d: RulesDraft, base?: RulesView, locale = "es", names: (kind: ApproverKind, ref: string) => string = (_k, r) => r): PreviewLine[] {
  const fmt = (n: number) => fmtAmount(n, locale);
  const out: PreviewLine[] = [];
  const th = optAmount(d.threshold);
  if (th > 0) out.push({ key: "adm.rules.pv.threshold", vars: { amount: fmt(th) } });
  else out.push({ key: "adm.rules.pv.noThreshold" });
  const tiers = d.tiers.map((t) => ({ ...t, n: parseAmount(t.amount) }))
    .filter((t) => t.n > 0 && t.kind && APPROVER_KINDS.includes(t.kind)).sort((a, b) => a.n - b.n);
  for (const t of tiers) {
    const hours = parseHours(t.hours) || parseHours(d.hours) || DEFAULT_DEADLINE_HOURS;
    out.push({
      key: t.commitment ? "doa.pv.tierKind" : "doa.pv.tier",
      vars: { amount: fmt(t.n), currency: curOf(t, d.currency), kind: t.kind, ref: t.ref ? names(t.kind as ApproverKind, t.ref) : "", hours, commitment: t.commitment },
    });
  }
  if (d.dualOn) {
    const amt = optAmount(d.dualAmount);
    if (amt > 0) out.push({ key: "adm.rules.pv.dualAmount", vars: { amount: fmt(amt) } });
    if (d.dualHighRisk) out.push({ key: "adm.rules.pv.dualRisk" });
    if ((base?.governance?.dual_approval?.actions?.length ?? 0) > 0) out.push({ key: "adm.rules.pv.dualActions" });
  }
  if (d.pricingOff) out.push({ key: "pricing.pv.off" });
  else {
    for (const t of [...d.discounts].map((x) => ({ ...x, n: parsePct(x.pct) })).filter((x) => x.n > 0 && x.n < 100 && x.kind).sort((a, b) => a.n - b.n)) {
      out.push({ key: "pricing.pv.tier", vars: { pct: String(t.n), kind: t.kind, ref: t.ref ? names(t.kind as ApproverKind, t.ref) : "" } });
    }
    const mm = d.minMargin.trim() === "" ? DEFAULT_MIN_MARGIN : parsePct(d.minMargin);
    if (!Number.isNaN(mm)) out.push({ key: "pricing.pv.margin", vars: { pct: String(mm) } });
  }
  out.push({ key: `pricing.pv.sod.${d.sod}` });
  if (d.newRecipient) out.push({ key: "adm.rules.pv.newRecipient" });
  out.push({ key: d.selfOk ? "doa.pv.selfOk" : "doa.pv.noSelf" });
  out.push({ key: "doa.pv.escalation", vars: { hours: parseHours(d.hours) || DEFAULT_DEADLINE_HOURS } });
  const g = base?.governance;
  const extra = (g?.deny_actions?.length ?? 0) + (g?.limits?.length ?? 0) + (g?.action_roles?.length ?? 0) + (g?.approval_categories?.length ?? 0)
    + (g?.amount_tiers ?? []).filter((t) => t.action).length + (base?.always_approve?.length ?? 0);
  if (extra > 0) out.push({ key: "adm.rules.pv.extra", vars: { n: extra } });
  return out;
}

export const isDirty = (a: RulesDraft, b: RulesDraft) => JSON.stringify(a) !== JSON.stringify(b);

/** A sensible next tier when "add" is pressed: double the last amount (1000 when there is none), the leader of the department. */
export function nextTier(d: RulesDraft): TierDraft {
  const last = Math.max(0, ...d.tiers.map((t) => parseAmount(t.amount) || 0), parseAmount(d.threshold) || 0);
  return { amount: String(last > 0 ? last * 2 : 1000), kind: d.tiers.length ? "direction" : "budget_owner", ref: "", currency: "", commitment: "", hours: "", role: "" };
}

export type AccessEffect = "deny" | "require_approval";
export type CapClass = "READ" | "DRAFT" | "WRITE" | "DESTRUCTIVE";
export const CAP_CLASSES: CapClass[] = ["READ", "DRAFT", "WRITE", "DESTRUCTIVE"];
export const PERSON_KINDS = ["employee", "contractor", "external", "auditor"] as const;
export const ROLES = ["owner", "admin", "member", "viewer", "lead"] as const;
export const FUNCTIONS = ["business", "platform", "compliance", "finance"] as const;
export const MAX_ACCESS_RULES = 100;

export interface AccessWhen {
  roles?: string[]; not_roles?: string[]; functions?: string[]; not_functions?: string[]; kinds?: string[]; not_kinds?: string[];
  departments?: string[]; branch?: boolean; dept_of?: "requester" | "agent";
  connectors?: string[]; classes?: CapClass[]; labels?: string[];
  amount_above?: number; amount_at_most?: number;
  recipient_domains?: string[]; recipient_not_in?: string[];
}
export interface AccessRule {
  id: string; description?: string; effect: AccessEffect; agent?: string; tool?: string; action?: string; when?: AccessWhen; disabled?: boolean;
}

/** What the form edits (strings for the free fields). */
export interface AccessDraft {
  id: string; description: string; effect: AccessEffect; disabled: boolean;
  tool: string; action: string;
  kinds: string[]; roles: string[]; functions: string[];
  dept: string; branch: boolean; deptOf: "requester" | "agent";
  classes: CapClass[]; labels: string; amountAbove: string;
  externalOf: string; // own domains: a recipient outside them is external
  /** Whatever the form does not edit is carried over untouched. */
  rest: AccessRule;
}

const csv = (s: string) => s.split(/[,;\n]/).map((x) => x.trim().toLowerCase()).filter(Boolean);
const uniq = (a: string[]) => [...new Set(a)];

export function toAccessDraft(r: AccessRule): AccessDraft {
  const w = r.when ?? {};
  return {
    id: r.id, description: r.description ?? "", effect: r.effect, disabled: !!r.disabled,
    tool: r.tool ?? "", action: r.action ?? "",
    kinds: w.kinds ?? [], roles: w.roles ?? [], functions: w.functions ?? [],
    dept: w.departments?.[0] ?? "", branch: !!w.branch, deptOf: w.dept_of ?? "requester",
    classes: w.classes ?? [], labels: (w.labels ?? []).join(", "), amountAbove: w.amount_above !== undefined ? String(w.amount_above) : "",
    externalOf: (w.recipient_not_in ?? []).join(", "),
    rest: r,
  };
}

/** The rule as the server stores it: the edited fields over what the form does not touch. */
export function toAccessRule(d: AccessDraft): AccessRule {
  const w: AccessWhen = { ...(d.rest.when ?? {}) };
  const set = <K extends keyof AccessWhen>(k: K, v: AccessWhen[K] | undefined, on: boolean) => { if (on) w[k] = v as AccessWhen[K]; else delete w[k]; };
  set("kinds", d.kinds, d.kinds.length > 0);
  set("roles", d.roles, d.roles.length > 0);
  set("functions", d.functions, d.functions.length > 0);
  set("departments", d.dept ? [d.dept] : undefined, !!d.dept);
  set("branch", true, !!d.dept && d.branch);
  set("dept_of", "agent", !!d.dept && d.deptOf === "agent");
  set("classes", d.classes, d.classes.length > 0);
  set("labels", uniq(csv(d.labels)), csv(d.labels).length > 0);
  set("amount_above", Number(d.amountAbove.replace(",", ".")), d.amountAbove.trim() !== "");
  set("recipient_not_in", uniq(csv(d.externalOf)), csv(d.externalOf).length > 0);
  const r: AccessRule = { ...d.rest, id: d.id, effect: d.effect };
  if (d.description.trim()) r.description = d.description.trim(); else delete r.description;
  if (d.tool.trim() && d.tool.trim() !== "*") r.tool = d.tool.trim().toLowerCase(); else delete r.tool;
  if (d.action.trim() && d.action.trim() !== "*") r.action = d.action.trim().toLowerCase(); else delete r.action;
  if (d.disabled) r.disabled = true; else delete r.disabled;
  if (Object.keys(w).length) r.when = w; else delete r.when;
  return r;
}

export function newAccessDraft(existing: AccessDraft[]): AccessDraft {
  let n = existing.length + 1;
  while (existing.some((x) => x.id === `regla-${n}`)) n++;
  return toAccessDraft({ id: `regla-${n}`, effect: "require_approval" });
}

export type AccessIssue = { key: string; vars?: Record<string, string | number>; field: string };

/** The same checks as the server (the server decides; this only saves a round trip). */
export function validateAccess(ds: AccessDraft[]): AccessIssue[] {
  const out: AccessIssue[] = [];
  if (ds.length > MAX_ACCESS_RULES) out.push({ key: "acc.err.many", vars: { max: MAX_ACCESS_RULES }, field: "access" });
  const seen = new Set<string>();
  ds.forEach((d, i) => {
    const f = `access${i}`;
    if (!d.id.trim() || seen.has(d.id)) { out.push({ key: "acc.err.id", vars: { n: i + 1 }, field: f }); return; }
    seen.add(d.id);
    if (d.amountAbove.trim() !== "" && !(/^\d+([.,]\d{1,2})?$/.test(d.amountAbove.trim()))) { out.push({ key: "acc.err.amount", vars: { n: i + 1 }, field: f }); return; }
    const r = toAccessRule(d);
    const star = (p?: string) => !p || p === "*";
    if (!r.when && star(r.tool) && star(r.action) && star(r.agent)) out.push({ key: "acc.err.broad", vars: { n: i + 1 }, field: f });
  });
  return out;
}

/** One sentence per rule as keys + variables (the screen translates). */
export function describeAccess(d: AccessDraft, names: { dept: (id: string) => string }): { key: string; vars: Record<string, string> } {
  const who = d.kinds.length ? d.kinds.join(" / ") : d.roles.length ? d.roles.join(" / ") : d.functions.length ? d.functions.join(" / ") : "";
  return {
    key: d.effect === "deny" ? "acc.sentence.deny" : "acc.sentence.ask",
    vars: {
      who: who || "—", what: [d.tool || "*", d.action || "*"].join("."), where: d.dept ? names.dept(d.dept) + (d.branch ? " +" : "") : "—",
      classes: d.classes.join(" / ") || "—",
    },
  };
}
