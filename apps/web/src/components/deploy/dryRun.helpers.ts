/** Reads and checks the payload typed into the dry-run box. Pure. */

export type PayloadProblem = 'json' | 'notObject' | 'noRows' | 'badValues' | 'empty';

export type PayloadResult =
  | { ok: true; body: Record<string, unknown>; nRows: number }
  | { ok: false; problem: PayloadProblem };

const isRecord = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

/**
 * A prediction body is `{rows: [{...}]}` or, shaped like a spreadsheet range,
 * `{columns: [...], values: [[...]]}`. A bare array or a single row object is
 * wrapped into `rows` (people paste those far more often).
 */
export function parsePayload(text: string): PayloadResult {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, problem: 'json' };
  }
  if (Array.isArray(parsed)) {
    if (parsed.length === 0) return { ok: false, problem: 'empty' };
    return parsed.every(isRecord) ? { ok: true, body: { rows: parsed }, nRows: parsed.length } : { ok: false, problem: 'badValues' };
  }
  if (!isRecord(parsed)) return { ok: false, problem: 'notObject' };
  if ('rows' in parsed) {
    const rows = parsed.rows;
    if (!Array.isArray(rows) || !rows.every(isRecord)) return { ok: false, problem: 'badValues' };
    return rows.length === 0 ? { ok: false, problem: 'empty' } : { ok: true, body: parsed, nRows: rows.length };
  }
  if ('columns' in parsed || 'values' in parsed) {
    const { columns, values } = parsed;
    if (!Array.isArray(columns) || !Array.isArray(values) || !values.every(Array.isArray)) return { ok: false, problem: 'badValues' };
    return values.length === 0 ? { ok: false, problem: 'empty' } : { ok: true, body: parsed, nRows: values.length };
  }
  // One bare row: {"age": 30, ...}
  return Object.keys(parsed).length === 0 ? { ok: false, problem: 'noRows' } : { ok: true, body: { rows: [parsed] }, nRows: 1 };
}

/** `0.9132` -> `{label, p}` of the most likely class, or null. */
export function topClass(probabilities: Record<string, number> | undefined): { label: string; p: number } | null {
  if (!probabilities) return null;
  let best: { label: string; p: number } | null = null;
  for (const [label, p] of Object.entries(probabilities)) {
    if (typeof p === 'number' && (!best || p > best.p)) best = { label, p };
  }
  return best;
}
