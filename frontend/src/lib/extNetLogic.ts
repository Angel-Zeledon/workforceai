/** Pure rules of the «red interna» option of external agents (tested in extNetLogic.test.mjs). Contract: backend/internal/api/external_net.go. */

export interface NetPolicy { enabled: boolean; allow: string[]; ports: number[]; updated_by?: string; updated_at?: string }

/** One line per entry: a network range (10.20.0.0/16), an internal address or a host name. Blank lines and duplicates go. */
export function parseAllow(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[\n,;]+/)) {
    const v = raw.trim().toLowerCase();
    if (v && !seen.has(v)) { seen.add(v); out.push(v); }
  }
  return out;
}

/** Ports as a list ("8443, 9000"); anything that is not a port is reported so the person can fix it. */
export function parsePorts(text: string): { ports: number[]; bad: boolean } {
  const ports: number[] = [];
  let bad = false;
  for (const raw of text.split(/[\s,;]+/).filter(Boolean)) {
    const n = Number(raw);
    if (!Number.isInteger(n) || n < 1 || n > 65535) bad = true; else if (!ports.includes(n)) ports.push(n);
  }
  return { ports, bad };
}

const METADATA = /^(169\.254\.|fe80:|127\.|::1$|localhost$|metadata\.)/i;
/** Quick look before sending: the server is the one that decides, this only avoids a round trip for what is never allowed. */
export function allowProblem(list: string[], enabled: boolean): string {
  if (enabled && list.length === 0) return "extnet.err.empty";
  if (list.length > 50) return "extnet.err.many";
  for (const e of list) {
    if (METADATA.test(e)) return "extnet.err.never";
    if (e === "0.0.0.0/0" || e === "::/0" || e === "*") return "extnet.err.all";
  }
  return "";
}

/** Cost rows of departments, biggest first, with the total. */
export interface DeptCost { office_id: string; office_name: string; calls: number; answered: number; cost_usd: number }
export function sortCosts(rows: DeptCost[]): DeptCost[] { return [...rows].sort((a, b) => b.cost_usd - a.cost_usd || a.office_name.localeCompare(b.office_name)); }
