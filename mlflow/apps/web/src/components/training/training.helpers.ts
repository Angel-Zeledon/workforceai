/** Small pure helpers of the training pages (tested without rendering). */
import {
  MAX_PREDICT_ROWS,
  type PackageFlavor,
  type PackageSignature,
  type TrainingEnvironment,
} from '@/api/training';

/** Versions grouped by name (newest version first); groups ordered by their newest version. */
export function groupEnvironments(envs: readonly TrainingEnvironment[]): [string, TrainingEnvironment[]][] {
  const groups = new Map<string, TrainingEnvironment[]>();
  for (const e of envs) groups.set(e.name, [...(groups.get(e.name) ?? []), e]);
  for (const list of groups.values()) list.sort((a, b) => b.version - a.version);
  return [...groups.entries()].sort((a, b) => (b[1][0]!.created_at > a[1][0]!.created_at ? 1 : -1));
}

export type PredictRowsResult =
  | { ok: true; rows: Record<string, unknown>[] }
  | { ok: false; error: 'invalidJson' | 'tooMany' };

/** The "Try a prediction" box: a JSON list of objects (one object alone is taken as one row). */
export function parsePredictRows(text: string): PredictRowsResult {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return { ok: false, error: 'invalidJson' };
  }
  const rows = Array.isArray(value) ? value : [value];
  const isRow = (r: unknown) => !!r && typeof r === 'object' && !Array.isArray(r);
  if (rows.length === 0 || !rows.every(isRow)) return { ok: false, error: 'invalidJson' };
  if (rows.length > MAX_PREDICT_ROWS) return { ok: false, error: 'tooMany' };
  return { ok: true, rows: rows as Record<string, unknown>[] };
}

/** A starting example for the prediction box, from the package's input signature. */
export function exampleRows(signature: PackageSignature | null): string {
  if (!signature || signature.inputs.length === 0) return '[{}]';
  const row: Record<string, unknown> = {};
  for (const f of signature.inputs) {
    const type = f.type.toLowerCase();
    row[f.name] = /int|long|float|double|number|decimal/.test(type)
      ? 0
      : /bool/.test(type)
        ? false
        : '';
  }
  return JSON.stringify([row], null, 2);
}

/** Checks the optional signature JSON of the import dialog: `{inputs: [...], outputs: [...]}`. */
export function isSignatureJson(text: string): boolean {
  if (!text.trim()) return true;
  try {
    const v = JSON.parse(text) as unknown;
    if (!v || typeof v !== 'object' || Array.isArray(v)) return false;
    const { inputs, outputs } = v as { inputs?: unknown; outputs?: unknown };
    const fields = (x: unknown) =>
      Array.isArray(x) &&
      x.every((f) => !!f && typeof f === 'object' && typeof (f as { name?: unknown }).name === 'string' && typeof (f as { type?: unknown }).type === 'string');
    return fields(inputs) && (outputs === undefined || fields(outputs));
  } catch {
    return false;
  }
}

/** File name of a batch's CSV download. */
export function batchFilename(packageName: string, jobId: string): string {
  const safe = packageName.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || 'model';
  return `${safe}-scores-${jobId.slice(0, 8)}.csv`;
}

/** Framework guessed from the file extension ('' = let the server read the package). */
export function flavorFromFilename(name: string): PackageFlavor | '' {
  const n = name.toLowerCase();
  if (n.endsWith('.onnx')) return 'onnx';
  if (n.endsWith('.pkl') || n.endsWith('.joblib')) return 'sklearn';
  if (n.endsWith('.pt') || n.endsWith('.pth')) return 'pytorch';
  if (n.endsWith('.keras') || n.endsWith('.h5')) return 'tensorflow';
  if (n.endsWith('.ubj')) return 'xgboost';
  if (n.endsWith('.cbm')) return 'catboost';
  return '';
}
