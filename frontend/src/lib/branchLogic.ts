/** Pure logic of the branch operations of the department tree (tests: branchLogic.test.mjs). Contract: backend/internal/api/office_branch.go. */

export interface Ref { id: string; name: string; path?: string }
export interface Issue { code: string; department?: Ref; limit_usd?: number; usd?: number }

/** What moving a branch changes (POST /offices/{id}/move/preview). `token` confirms it. */
export interface MovePreview {
  token: string;
  office: Ref;
  from_parent: Ref;
  to_parent: Ref;
  from_path: string;
  to_path: string;
  depth: { before: number; after: number; max: number };
  departments: number;
  people: number;
  agents: number;
  pending_approvals: number;
  leaders: { lose: Ref[]; gain: Ref[] };
  rules: { office: Ref; change: "added" | "removed" }[];
  visibility: { before: string; after: string };
  budget: { direction: string; above_before_usd: number; above_after_usd: number; allocated_usd: number; split_share_lost: boolean };
  autonomy: { before: string; after: string; direction: string; lowered_total: number; lowered: { agent_id: string; name: string; from: string; to: string }[] };
  blockers: Issue[];
}

export interface ArchivePreview {
  token: string;
  office: Ref;
  departments: Ref[];
  agents: number;
  placed: number;
  members: number;
  pending_approvals: number;
  recover_until: string;
  blockers: Issue[];
}

export interface ClosedBranch {
  id: string;
  name: string;
  parent_id: string;
  parent_name: string;
  parent_closed: boolean;
  departments: number;
  reason: "archived" | "merged";
  merged_into: Ref;
  archived_at: string;
  recover_until: string;
  can_restore: boolean;
}

export interface LevelChange { agent_id: string; name: string; from: string; to: string }
export interface CeilingResult { view: CeilingView; lowered: LevelChange[]; applied: boolean }
export interface CeilingView { office: Ref; own: string; inherited: string; effective: string; by: Ref; can_set: boolean; can_loosen: boolean }
export interface SplitChild { office: Ref; pct: number; limit_usd: number; in_sync: boolean }
export interface SplitView { office: Ref; limit_usd: number; above_usd: number; allocated_usd: number; free_usd: number; pct: number; children: SplitChild[]; can_split: boolean }

/** The refusals of the branch operations: their sentences are `branch.err.<code>`. */
export const BRANCH_CODES = [
  "confirmation_required", "tree_changed", "blocked", "general_root", "name_taken", "too_deep", "not_found", "parent_closed",
  "above_inherited", "ceiling_invalid", "no_limit_to_split", "not_a_child", "over_100", "share_invalid", "over_allocated", "budget_over_allocated",
  "has_agents", "has_people", "has_pending_approvals", "legal_hold", "not_your_branch", "only_down", "humans_only",
] as const;

const codeOf = (err: unknown): string | undefined => {
  const c = err && typeof err === "object" ? (err as { code?: unknown }).code : undefined;
  return typeof c === "string" ? c : undefined;
};

export function branchErrorKey(err: unknown): string | null {
  const c = codeOf(err);
  return c && (BRANCH_CODES as readonly string[]).includes(c) ? `branch.err.${c}` : null;
}

/** The tree changed while the person was reading the preview: the screen reads it again and asks again. */
export const isTreeChanged = (err: unknown): boolean => codeOf(err) === "tree_changed";

/** The preview that came with a refused confirmation (the body of tree_changed carries the new one), when there is one. */
export function previewFromError(err: unknown): MovePreview | null {
  const body = err && typeof err === "object" ? (err as { body?: { details?: unknown } }).body : undefined;
  const d = body?.details as Partial<MovePreview> | undefined;
  return d && typeof d.token === "string" ? (d as MovePreview) : null;
}

export interface Line { key: string; vars: Record<string, string | number> }

/**
 * What the person reads before confirming: one sentence per thing that changes, nothing for what stays. The strictest of the
 * rules wins down the tree, so "stricter" and "looser" are said plainly.
 */
export function previewLines(p: MovePreview): Line[] {
  const out: Line[] = [];
  out.push({ key: "branch.pv.where", vars: { name: p.office.name, from: p.from_path, to: p.to_path } });
  out.push({ key: "branch.pv.size", vars: { departments: p.departments, people: p.people, agents: p.agents } });
  if (p.pending_approvals > 0) out.push({ key: p.pending_approvals === 1 ? "branch.pv.pending.one" : "branch.pv.pending.other", vars: { n: p.pending_approvals } });
  for (const l of p.leaders.lose) out.push({ key: "branch.pv.leaderLose", vars: { name: l.name } });
  for (const l of p.leaders.gain) out.push({ key: "branch.pv.leaderGain", vars: { name: l.name } });
  for (const r of p.rules) out.push({ key: r.change === "added" ? "branch.pv.ruleAdded" : "branch.pv.ruleRemoved", vars: { office: r.office.name } });
  if (p.visibility.before !== p.visibility.after) out.push({ key: p.visibility.after === "private" ? "branch.pv.becomesPrivate" : "branch.pv.becomesOpen", vars: {} });
  if (p.budget.direction === "stricter") out.push({ key: "branch.pv.budgetStricter", vars: { usd: p.budget.above_after_usd } });
  else if (p.budget.direction === "looser") out.push({ key: "branch.pv.budgetLooser", vars: {} });
  if (p.budget.split_share_lost) out.push({ key: "branch.pv.shareLost", vars: {} });
  if (p.autonomy.direction === "stricter") out.push({ key: "branch.pv.autonomyStricter", vars: { n: p.autonomy.lowered_total } });
  else if (p.autonomy.direction === "looser") out.push({ key: "branch.pv.autonomyLooser", vars: {} });
  return out;
}

/** The sentence of a blocker (`branch.block.<code>`), with the department it names. */
export const blockerLine = (b: Issue): Line => ({ key: `branch.block.${b.code}`, vars: { name: b.department?.name ?? "" } });

/** The move can be confirmed: there is a preview, nothing blocks it and the person has not changed the destination since. */
export const canConfirmMove = (p: MovePreview | null, destination: string, previewedFor: string): boolean =>
  !!p && p.blockers.length === 0 && destination === previewedFor;

/** The places a branch can go: not itself, not what hangs from it, not where it already is. */
export function destinations<T extends { id: string; general?: boolean }>(rows: T[], inBranch: ReadonlySet<string>, fromParent: string): T[] {
  return rows.filter((r) => !inBranch.has(r.id) && r.id !== fromParent);
}

// ---- closing and restoring ----

/** One sentence per thing closing a branch does or needs (the blockers come as their own sentences). */
export function archiveLines(p: ArchivePreview): Line[] {
  const out: Line[] = [{ key: "branch.ar.what", vars: { name: p.office.name, departments: p.departments.length } }];
  out.push({ key: "branch.ar.kept", vars: {} });
  if (p.members > 0) out.push({ key: "branch.ar.members", vars: { n: p.members } });
  return out;
}

const DAY = 86400_000;

/** Whole days left to restore a closed branch (0 = today is the last chance or it is over; never negative). */
export function daysLeft(until: string | null | undefined, now: number): number {
  const t = until ? Date.parse(until) : NaN;
  return Number.isFinite(t) ? Math.max(0, Math.ceil((t - now) / DAY)) : 0;
}

/** The sentence under a closed branch: what is left of its recovery period, or that it can no longer come back. */
export function recoveryLine(c: Pick<ClosedBranch, "can_restore" | "recover_until">, now: number): Line {
  if (!c.can_restore) return { key: "branch.cl.over", vars: {} };
  const n = daysLeft(c.recover_until, now);
  return { key: n <= 1 ? "branch.cl.lastDay" : "branch.cl.days", vars: { n } };
}

// ---- autonomy ceilings ----

const LEVELS = ["suggest", "approve_each", "rules", "autonomous"] as const;
export const CEILING_LEVELS = LEVELS;
const rankOf = (l: string): number => (LEVELS as readonly string[]).indexOf(l);

/**
 * The levels the person can choose as the ceiling of a department. Nobody can go above what the departments above already
 * allow (it would change nothing), and a leader can only lower what is set: the direction alone can raise or remove it.
 * "" (no ceiling of its own) is offered to the direction only.
 */
export function ceilingChoices(v: Pick<CeilingView, "own" | "inherited" | "can_loosen">): string[] {
  let top = LEVELS.length - 1;
  if (v.inherited) top = Math.min(top, rankOf(v.inherited));
  if (!v.can_loosen && v.own) top = Math.min(top, rankOf(v.own));
  const out: string[] = LEVELS.slice(0, top + 1);
  return v.can_loosen ? ["", ...out] : out;
}

/** What choosing this ceiling does to the agents: how many are put down (the dry run says). */
export const loweredLine = (n: number): Line => ({ key: n === 0 ? "branch.ce.none" : n === 1 ? "branch.ce.one" : "branch.ce.other", vars: { n } });

// ---- budget split ----

export interface ShareDraft { child_id: string; pct: number }

/** The percentages the person typed, as they are sent: only the children with a share above zero; text that is not a number is zero. */
export function sharesToSend(pcts: Record<string, string>): ShareDraft[] {
  return Object.entries(pcts).map(([child_id, raw]) => ({ child_id, pct: Math.round(Number(String(raw).replace(",", ".")) * 100) / 100 }))
    .filter((x) => Number.isFinite(x.pct) && x.pct > 0);
}

export const sharesTotal = (list: ShareDraft[]): number => Math.round(list.reduce((a, x) => a + x.pct, 0) * 100) / 100;

/** The problem with the draft, as a sentence key, or null when it can be sent. */
export function splitProblem(pcts: Record<string, string>): string | null {
  for (const raw of Object.values(pcts)) {
    const n = Number(String(raw).replace(",", "."));
    if (raw.trim() !== "" && (!Number.isFinite(n) || n < 0 || n > 100)) return "branch.err.share_invalid";
  }
  return sharesTotal(sharesToSend(pcts)) > 100 ? "branch.err.over_100" : null;
}

/** What a child gets from a limit, in dollars, rounded down to the cent (the server does the same, so the screen shows what will be). */
export const shareAmount = (limitUsd: number, pct: number): number => Math.floor(limitUsd * pct) / 100;

/** What is left unassigned of the limit with this draft. */
export const unassignedUsd = (limitUsd: number, list: ShareDraft[]): number => Math.max(0, Math.round((limitUsd - list.reduce((a, x) => a + shareAmount(limitUsd, x.pct), 0)) * 100) / 100);
