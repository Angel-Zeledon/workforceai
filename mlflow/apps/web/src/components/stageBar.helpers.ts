/** The steps of a pipeline, in order. They only exist inside the pipeline page. */
export const STAGES = ['data', 'columns', 'models', 'train', 'results', 'deploy'] as const;
export type StageKey = (typeof STAGES)[number];
export type StageState = 'done' | 'todo' | 'problem';

export interface StageInfo {
  state: StageState;
  /** One short line of what is in it ("5 transformations"). */
  summary: string;
}

export interface StagePlace {
  stage: StageKey;
  /** Transformation open in the editor (`?op=`). */
  op: string | null;
  /** The URL says which step to show. */
  explicit: boolean;
}

/**
 * Step named in the URL (`?step=`); the columns when there is none. Links made
 * before the steps were unified used `?stage=` and `?step=<transformation>`.
 */
export function readPlace(params: URLSearchParams): StagePlace {
  const step = params.get('step');
  const key = STAGES.find((s) => s === step);
  if (key) return { stage: key, op: params.get('op'), explicit: true };
  const old = params.get('stage');
  const stage = old === 'review' ? 'train' : (STAGES.find((s) => s === old) ?? 'columns');
  return { stage, op: params.get('op') ?? step, explicit: old !== null || step !== null };
}

/** The params with another step open; everything else stays as it was left. */
export function placeParams(params: URLSearchParams, stage: StageKey, op: string | null = null): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete('stage');
  // Moving on is the answer to the first-visit note.
  next.delete('welcome');
  next.set('step', stage);
  if (op) next.set('op', op);
  else next.delete('op');
  return next;
}
