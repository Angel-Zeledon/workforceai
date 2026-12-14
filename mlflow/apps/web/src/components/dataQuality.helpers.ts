import type { TFunction } from 'i18next';
import { formatFixed, formatInteger } from '@/i18n/format';

const TASK_LABEL: Record<string, string> = {
  classification: 'Classification',
  regression: 'Regression',
  clustering: 'Clustering',
  anomaly: 'Anomaly detection',
  time_series: 'Time series',
};

/** English task label. Kept for callers outside the `data` namespace; new code uses `taskLabelKey`. */
export function taskLabel(task: string): string {
  return TASK_LABEL[task] ?? task;
}

const TASK_LABEL_KEY = {
  classification: 'tasks.classification',
  regression: 'tasks.regression',
  clustering: 'tasks.clustering',
  anomaly: 'tasks.anomaly',
  time_series: 'tasks.timeSeries',
} as const;

export type TaskLabelKey = (typeof TASK_LABEL_KEY)[keyof typeof TASK_LABEL_KEY];

/** `data` namespace key for a task's label, or null for a task this UI does not know. */
export function taskLabelKey(task: string): TaskLabelKey | null {
  return (TASK_LABEL_KEY as Record<string, TaskLabelKey | undefined>)[task] ?? null;
}

const KIND_LABEL_KEY = {
  numeric: 'kinds.numeric',
  categorical: 'kinds.categorical',
  datetime: 'kinds.datetime',
  boolean: 'kinds.boolean',
  text: 'kinds.text',
} as const;

const KIND_SHORT_KEY = {
  numeric: 'kindsShort.numeric',
  categorical: 'kindsShort.categorical',
  datetime: 'kindsShort.datetime',
  boolean: 'kindsShort.boolean',
  text: 'kindsShort.text',
} as const;

type KindLabelKey = (typeof KIND_LABEL_KEY)[keyof typeof KIND_LABEL_KEY];
type KindShortKey = (typeof KIND_SHORT_KEY)[keyof typeof KIND_SHORT_KEY];

/** Key for a column kind's label, or null for a kind this UI does not know. */
export function kindLabelKey(kind: string): KindLabelKey | null {
  return (KIND_LABEL_KEY as Record<string, KindLabelKey | undefined>)[kind] ?? null;
}

/** Key for a column kind's three-letter chip, or null for an unknown kind. */
export function kindShortKey(kind: string): KindShortKey | null {
  return (KIND_SHORT_KEY as Record<string, KindShortKey | undefined>)[kind] ?? null;
}

const WARNING_KIND_KEY = {
  constant: 'warningKinds.constant',
  duplicates: 'warningKinds.duplicates',
  high_cardinality: 'warningKinds.highCardinality',
  id_like: 'warningKinds.idLike',
  missing: 'warningKinds.missing',
  possible_leakage: 'warningKinds.possibleLeakage',
  class_imbalance: 'warningKinds.classImbalance',
  rare_class: 'warningKinds.rareClass',
  duplicate_columns: 'warningKinds.duplicateColumns',
  high_correlation: 'warningKinds.highCorrelation',
  outliers: 'warningKinds.outliers',
} as const;

type WarningKindKey = (typeof WARNING_KIND_KEY)[keyof typeof WARNING_KIND_KEY];

/** Label for a profile warning kind; an unknown kind shows with spaces for underscores. */
export function warningKindLabel(kind: string, t: TFunction<'data'>): string {
  const key = (WARNING_KIND_KEY as Record<string, WarningKindKey | undefined>)[kind];
  return key ? t(key) : kind.replace(/_/g, ' ');
}

type Params = Record<string, unknown> | null | undefined;

const DIGITS: Record<string, number> = { r: 3, strength: 2, threshold: 2 };

function camel(code: string): string {
  return code.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());
}

/** Numbers formatted for the reader's locale; strings and other values pass through. */
function formatParams(params: Params): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(params ?? {})) {
    // `count` stays a number: i18next picks the plural form from it.
    if (typeof v !== 'number' || k === 'count') out[k] = v;
    else if (k in DIGITS) out[k] = formatFixed(v, DIGITS[k]);
    else out[k] = Number.isInteger(v) ? formatInteger(v) : formatFixed(v, 1);
  }
  return out;
}

/**
 * A server sentence in the reader's language: `data:<ns>.<key>` filled from the
 * server's `params`. Without params (an older server) or without a matching
 * string, the server's own text is shown as sent.
 */
function localised(
  t: TFunction<'data'>,
  key: string,
  params: Params,
  fallback: string,
): string {
  if (!params) return fallback;
  return t(key as 'quality.scoreTitle', { ...formatParams(params), defaultValue: fallback });
}

/** A profile warning's sentence (`data:warningText.<kind>`). */
export function warningText(
  w: { kind: string; message: string; params?: Params },
  t: TFunction<'data'>,
): string {
  let name = camel(w.kind);
  if (w.kind === 'possible_leakage' && typeof w.params?.verdict === 'string') {
    name = `possibleLeakage_${w.params.verdict}`;
  }
  const params =
    w.kind === 'possible_leakage' && w.params
      ? { ...w.params, measure: t(`quality.measure.${String(w.params.measure_code)}` as 'quality.scoreTitle') }
      : w.params;
  return localised(t, `warningText.${name}`, params, w.message);
}

/** One quality-score component's one-line arithmetic. */
export function qualityDetailText(
  c: { name: string; detail: string; params?: Params },
  t: TFunction<'data'>,
): string {
  const name =
    c.name === 'leakage' && c.params?.count === 0 ? 'leakageNone' : camel(c.name);
  return localised(t, `quality.detail.${name}`, c.params, c.detail);
}

/** Why a task was suggested (`data:quality.reason.<reason_code>`). */
export function suggestionReasonText(
  s: { reason: string; reason_code?: string; params?: Params },
  t: TFunction<'data'>,
): string {
  if (!s.reason_code) return s.reason;
  return localised(t, `quality.reason.${camel(s.reason_code)}`, s.params, s.reason);
}

/** Name of the statistic behind a leakage score. */
export function leakageMeasureText(
  score: { measure: string; measure_code?: string },
  t: TFunction<'data'>,
): string {
  if (!score.measure_code) return score.measure;
  return t(`quality.measure.${score.measure_code}` as 'quality.scoreTitle', {
    defaultValue: score.measure,
  });
}
