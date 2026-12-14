/**
 * "Te necesitan" (docs/architecture/needs-you.md): pure rules of the list. Contract: backend/internal/api/needs_you.go.
 * The server decides what each person sees and may resolve; this file only shows it.
 */

export type NeedsYouKind = "approval" | "question" | "suggestion" | "trust" | "quota" | "overage" | "agent_change" | "desk" | "connection" | "xreq" | "exceptional" | "mcp_confirm";

export interface NeedsYouItem {
  /** approval | question | suggestion | trust, or a newer kind (shown with a generic label and its link). */
  kind: string;
  id: string;
  title: string;
  detail?: string;
  agent_id?: string;
  agent_name?: string;
  office_id?: string;
  office_name?: string;
  created_at: string;
  risk?: string;
  double?: boolean;
  /** Nobody else can decide this approval: the person who asked for it may, leaving a reason. */
  self_only?: boolean;
  urgency: "high" | "normal" | "low";
  /** Route of the screen where the item is resolved. */
  target: string;
  /** May be resolved from the list in one step. */
  direct: boolean;
  action?: string;
  project_name?: string;
  signal?: string;
  params?: Record<string, string>;
  options?: string[];
  proposal_kind?: "promotion" | "demotion" | string;
  from_level?: string;
  to_level?: string;
}

export interface NeedsYouResult {
  items: NeedsYouItem[];
  total: number;
  counts: Record<string, number>;
  truncated?: boolean;
  unavailable?: string[];
}

export const KIND_ORDER: NeedsYouKind[] = ["approval", "question", "suggestion", "trust", "quota", "overage", "agent_change", "desk", "connection", "xreq", "exceptional", "mcp_confirm"];

const EXPIRY_TITLE: Record<string, string> = {
  expired: "evidence.needs.expired", proposed: "evidence.needs.proposed", renewal: "evidence.needs.renewal", expiring: "evidence.needs.expiring",
};

/** The existing live events that change what waits for a person (no channel of its own). */
const FRAMES = new Set([
  "approval.requested", "approval.resolved", "approval.progress",
  "question.asked", "question.resolved", "task.needs_input",
  "trust.proposal", "agent.autonomy_changed",
  "initiative.raised", "initiative.resolved",
  "connection.status_changed",
  "desk.escalated", "desk.answered",
]);
export const isNeedsYouFrame = (type: string) => FRAMES.has(type);

export type NeedsYouAction = "approve" | "reject" | "accept" | "dismiss";

/** What may be done from the list. Approving a high-risk approval, answering a question or deciding a trust
 * proposal needs their own screen: the list only links there. */
export function actionsOf(it: Pick<NeedsYouItem, "kind" | "direct">): NeedsYouAction[] {
  if (it.kind === "approval") return it.direct ? ["approve", "reject"] : ["reject"];
  if (it.kind === "suggestion" && it.direct) return ["accept", "dismiss"];
  return [];
}

/** «Tu herramienta X quiere detener el departamento Y»: the words of a destructive MCP call that waits for its person. The
 * action is an i18n key per tool (a tool without its own sentence gets the generic one with the tool's title). */
export function mcpConfirmRef(it: Pick<NeedsYouItem, "office_name" | "params">): { app: string; actionKey: string; actionVars: Record<string, string> } {
  const tool = it.params?.tool ?? "";
  const known = ["stop_department", "kill_switch"].includes(tool);
  return {
    app: it.params?.app || "",
    actionKey: known ? `mcpconf.act.${tool}` : "mcpconf.act.other",
    actionVars: { office: it.office_name || it.params?.office_name || "", tool: it.params?.tool_title || tool },
  };
}

export type TitleRef = { text: string } | { key: string; vars: Record<string, string> };

/** The title in plain words: the source's own text; a trust proposal composed in the viewer's language (the level is
 * an i18n key the caller translates). */
export function titleRef(it: Pick<NeedsYouItem, "kind" | "title" | "proposal_kind" | "agent_name" | "agent_id" | "to_level"> & { params?: Record<string, string> }): TitleRef {
  if (it.kind === "permission_expiry") {
    return { key: EXPIRY_TITLE[it.params?.state ?? ""] ?? "evidence.needs.expiring", vars: { agent: it.agent_name || it.agent_id || "", category: `perm.cat.${it.params?.category ?? ""}` } };
  }
  if (it.kind === "trust") {
    return { key: it.proposal_kind === "demotion" ? "needsYou.trust.demotion" : "needsYou.trust.promotion",
      vars: { agent: it.agent_name || it.agent_id || "", level: `autonomy.${it.to_level || ""}` } };
  }
  return it.title?.trim() ? { text: it.title } : { key: "needsYou.untitled", vars: {} };
}

/** The label key of a kind (unknown kinds share one). */
export const kindKey = (kind: string) =>
  kind === "agent_change" ? "empchg.kind" : kind === "connection" ? "mcpoauth.needs.kind" : kind === "helper_ending" ? "helper2.kind.ending" : kind === "permission_expiry" ? "evidence.needs.kind" : kind === "member_ending" ? "struct.needs.kind" : kind === "intake" || kind === "intake_card" ? "intake.kind" : KIND_ORDER.includes(kind as NeedsYouKind) ? `needsYou.kind.${kind}` : "needsYou.kind.other";

/** The tabs: everything, then each kind with something waiting (fixed order; newer kinds after). */
export function kindTabs(r: Pick<NeedsYouResult, "total" | "counts">): { kind: string; count: number }[] {
  const out = [{ kind: "", count: r.total }];
  const known = KIND_ORDER.filter((k) => (r.counts[k] || 0) > 0).map((k) => ({ kind: k as string, count: r.counts[k] }));
  const extra = Object.keys(r.counts).filter((k) => !KIND_ORDER.includes(k as NeedsYouKind) && r.counts[k] > 0).sort()
    .map((k) => ({ kind: k, count: r.counts[k] }));
  return [...out, ...known, ...extra];
}

export const filterKind = (items: NeedsYouItem[], kind: string) => (kind ? items.filter((i) => i.kind === kind) : items);

/** The list after the person resolved an item here (before the server's next answer). */
export function withoutItem(r: NeedsYouResult, kind: string, id: string): NeedsYouResult {
  if (!r.items.some((i) => i.kind === kind && i.id === id)) return r;
  return {
    ...r,
    items: r.items.filter((i) => !(i.kind === kind && i.id === id)),
    total: Math.max(0, r.total - 1),
    counts: { ...r.counts, [kind]: Math.max(0, (r.counts[kind] || 0) - 1) },
  };
}

export const badgeText = (n: number) => (n <= 0 ? "" : n > 99 ? "99+" : String(n));

/** What a failed confirmation on screen says (an i18n key), by what the server answered: it expired (410), it was already
 * decided (409) or it is not there / not the person's (404). Anything else: "" (the generic error text is used). */
export function mcpConfirmErrorKey(err: unknown): string {
  const status = err !== null && typeof err === "object" && typeof (err as { status?: unknown }).status === "number" ? (err as { status: number }).status : 0;
  return status === 410 ? "mcpconf.expired" : status === 409 ? "mcpconf.decided" : status === 404 ? "mcpconf.gone" : "";
}
