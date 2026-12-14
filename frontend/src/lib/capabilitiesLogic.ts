/** Capabilities of an agent (skills, tools, connections): pure helpers of the sheet, the catalog and the department view.
 * The server decides what is on, off or locked; these functions only group and word it. */

export type CapKind = "skill" | "tool" | "connection";
export const CAP_KINDS: readonly CapKind[] = ["skill", "tool", "connection"];

/** The tools an agent can have (the names the sheet words as cap.tool.<id>). */
export const TOOL_IDS = ["artifacts", "ats", "bi", "calculator", "calendar", "code", "contract_review", "crm", "docs", "email", "fs", "fs_read", "inventory", "ledger", "planner", "proposal_builder", "repo_read", "spreadsheet", "web"] as const;

export interface PickOption { id: string; label: string }
/** The options of the department picker for a kind, sorted by label: nobody types a technical name. */
export function sortOptions(opts: PickOption[]): PickOption[] {
  return [...opts].sort((a, b) => a.label.localeCompare(b.label));
}

export interface CapItem {
  kind: CapKind;
  id: string;
  enabled: boolean;
  /** Locked from above: nothing below can turn it on again. */
  forbidden: boolean;
  /** The scope that decided it: "company", "office:<id>" or "agent" ("" = nobody, it is on by default). */
  by?: string;
  why?: string;
  name?: string;
}

export interface CapTool { name: string; risk: "READ" | "DRAFT" | "WRITE" | "DESTRUCTIVE"; approval: string; about?: string }
export interface CapEntry {
  id: string; kind: string; name: string; vendor: string; transport: string; concrete: boolean; addable: boolean;
  professions: string[]; what: string; data: string; tools: CapTool[];
}

/** Who decided: the company, a department (named by the sheet) or the agent itself. */
export function decidedBy(by: string | undefined): "none" | "company" | "office" | "agent" {
  if (!by) return "none";
  if (by === "company") return "company";
  if (by.startsWith("office:")) return "office";
  return "agent";
}

export function groupItems(items: CapItem[]): Record<CapKind, CapItem[]> {
  const out: Record<CapKind, CapItem[]> = { skill: [], tool: [], connection: [] };
  for (const it of items) if (it.kind in out) out[it.kind].push(it);
  return out;
}

/** What a toggle may do with an item: a locked one cannot be turned on; an agent never locks (it only turns off or back on). */
export function canToggle(it: CapItem): boolean { return !it.forbidden; }

/** The mode a click on the toggle asks for: off when it is on, back on (or to the default) when it is off. */
export function nextMode(it: CapItem): "off" | "default" { return it.enabled ? "off" : "default"; }

/** Search and filter of the catalog (the server filters too; this keeps typing instant). */
export function filterEntries(entries: CapEntry[], q: string, profession: string, kind: string): CapEntry[] {
  const s = q.trim().toLowerCase();
  return entries.filter((e) =>
    (!profession || e.professions.includes(profession)) &&
    (!kind || e.kind === kind) &&
    (!s || `${e.name} ${e.vendor} ${e.what} ${e.data}`.toLowerCase().includes(s)));
}

/** The riskiest class among the tools of an entry (what the person should read first). */
export function worstRisk(tools: CapTool[]): CapTool["risk"] {
  const rank = { READ: 0, DRAFT: 1, WRITE: 2, DESTRUCTIVE: 3 } as const;
  return tools.reduce<CapTool["risk"]>((w, t) => (rank[t.risk] > rank[w] ? t.risk : w), "READ");
}

/** Tools that change something outside need a person's approval every time, whatever the autonomy. */
export function needsApproval(risk: CapTool["risk"]): boolean { return risk === "WRITE" || risk === "DESTRUCTIVE"; }

export interface BulkRow { agent_id: string; name: string; role: string; off: { kind: CapKind; id: string; forbidden: boolean; by?: string }[]; total: number }
