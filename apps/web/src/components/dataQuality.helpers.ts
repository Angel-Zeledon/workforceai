import type { TFunction } from 'i18next';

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
} as const;

type WarningKindKey = (typeof WARNING_KIND_KEY)[keyof typeof WARNING_KIND_KEY];

/** Label for a profile warning kind; an unknown kind shows with spaces for underscores. */
export function warningKindLabel(kind: string, t: TFunction<'data'>): string {
  const key = (WARNING_KIND_KEY as Record<string, WarningKindKey | undefined>)[kind];
  return key ? t(key) : kind.replace(/_/g, ' ');
}
