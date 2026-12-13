// The switch of a department (backend/internal/controls/officestop.go). The server decides who may stop or resume and what
// a stop covers; this only reads the answer and finds which stop applies to a department of the tree.

export interface OfficeStop {
  office_id: string;
  name: string;
  path?: string;
  reason: string;
  stopped_by: string;
  stopped_by_name?: string;
  stopped_at: string;
  can_resume: boolean;
}

export interface OfficeStopList { stops: OfficeStop[]; all: boolean; manageable: string[] }

export function readStops(raw: unknown): OfficeStopList {
  const r = (raw ?? {}) as Partial<OfficeStopList>;
  return { stops: Array.isArray(r.stops) ? r.stops : [], all: r.all === true, manageable: Array.isArray(r.manageable) ? r.manageable : [] };
}

/** The stop that applies to a department: its own or, failing that, the nearest one above it. `chain` = the department, then
 * the departments above it, nearest first. */
export function stopFor(stops: OfficeStop[], chain: string[]): { stop: OfficeStop; own: boolean } | null {
  for (let i = 0; i < chain.length; i++) {
    const s = stops.find((x) => x.office_id === chain[i]);
    if (s) return { stop: s, own: i === 0 };
  }
  return null;
}

/** The department and the ones above it, nearest first, from the flat list of rows (id, parent_id). General is the root. */
export function chainOf(rows: { id: string; parent_id?: string; general?: boolean }[], id: string): string[] {
  const by = new Map(rows.map((r) => [r.id, r]));
  const out: string[] = [];
  for (let cur = id, guard = 0; cur && guard < 32; guard++) {
    out.push(cur);
    const r = by.get(cur);
    if (!r || r.general) break;
    cur = r.parent_id || rows.find((x) => x.general)?.id || "";
    if (out.includes(cur)) break;
  }
  return out;
}

/** Whether the viewer may stop this department: the direction (all) or the leader of it or of one above it (manageable). */
export function mayStop(list: OfficeStopList, officeId: string, general: boolean): boolean {
  if (list.all) return true;
  return !general && list.manageable.includes(officeId);
}
