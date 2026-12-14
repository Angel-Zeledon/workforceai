/** Pure helpers of the own-estimator form. */

import type { EstimatorWrite } from '@/api/modelBreadth';

export const NAME_RE = /^[a-z][a-z0-9_]{0,31}$/;
export const ENTRY_RE = /^[A-Za-z_][\w.]*:[A-Za-z_]\w*$/;

export type EstimatorProblem = 'name' | 'entrypoint' | 'params';

export interface EstimatorForm {
  name: string;
  displayName: string;
  task: 'classification' | 'regression';
  entrypoint: string;
  environmentId: string;
  /** JSON object of constructor arguments, or blank. */
  params: string;
}

export const EMPTY: EstimatorForm = { name: '', displayName: '', task: 'classification', entrypoint: '', environmentId: '', params: '' };

/** Default parameters as an object; `'invalid'` unless blank or a flat JSON object of numbers, text, booleans or null. */
export function parseParams(text: string): EstimatorWrite['default_params'] | 'invalid' {
  if (!text.trim()) return undefined;
  try {
    const v: unknown = JSON.parse(text);
    if (!v || typeof v !== 'object' || Array.isArray(v)) return 'invalid';
    const ok = Object.values(v).every((x) => x === null || ['string', 'number', 'boolean'].includes(typeof x));
    return ok ? (v as NonNullable<EstimatorWrite['default_params']>) : 'invalid';
  } catch {
    return 'invalid';
  }
}

export function estimatorProblem(f: EstimatorForm): EstimatorProblem | null {
  if (!NAME_RE.test(f.name)) return 'name';
  if (!ENTRY_RE.test(f.entrypoint.trim()) || f.entrypoint.trim().length > 200) return 'entrypoint';
  return parseParams(f.params) === 'invalid' ? 'params' : null;
}

export function buildEstimator(f: EstimatorForm): EstimatorWrite {
  const params = parseParams(f.params);
  return {
    name: f.name,
    task: f.task,
    entrypoint: f.entrypoint.trim(),
    ...(f.displayName.trim() ? { display_name: f.displayName.trim() } : {}),
    ...(f.environmentId ? { environment_id: f.environmentId } : {}),
    ...(params && params !== 'invalid' ? { default_params: params } : {}),
  };
}
