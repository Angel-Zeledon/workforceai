/** Reads the rows a person typed into the "test a prediction" box. */

export type RowsProblem = 'json' | 'notRows' | 'empty' | 'notObjects';

export type RowsResult =
  | { ok: true; rows: Record<string, unknown>[] }
  | { ok: false; problem: RowsProblem };

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

/**
 * Accepts a JSON array of row objects. A single object is wrapped into a
 * one-row list (people paste one record far more often than a list), and every
 * other shape is named so the form can say what to change.
 */
export function parseRows(text: string): RowsResult {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, problem: 'json' };
  }
  const list = isRecord(parsed) ? [parsed] : parsed;
  if (!Array.isArray(list)) return { ok: false, problem: 'notRows' };
  if (list.length === 0) return { ok: false, problem: 'empty' };
  if (!list.every(isRecord)) return { ok: false, problem: 'notObjects' };
  return { ok: true, rows: list };
}
