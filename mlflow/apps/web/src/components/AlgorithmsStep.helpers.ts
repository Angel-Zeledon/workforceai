import { localizeError, parseApiError } from '@/api/errors';
import type {
  ForecastSettings,
  ModelCard,
  ModelParameterCard,
  ModelSelection,
  ModelSelectionEntry,
  TaskType,
  ValidationSettings,
} from '@/api/types';
import { minRowsForForecast, resolveForecast } from './ForecastSettings.helpers';
import { validateSpace } from './hpoSpace';
import {
  hasValidationSettings,
  resolveValidation,
  validationProblem,
} from './ValidationSettings.helpers';

/** Task tabs of the algorithm list; `label` is an `experiments` catalogue key. */
export const TASK_TABS = [
  { value: 'classification', label: 'algorithms.tasks.classification' },
  { value: 'regression', label: 'algorithms.tasks.regression' },
  { value: 'clustering', label: 'algorithms.tasks.clustering' },
  { value: 'anomaly', label: 'algorithms.tasks.anomaly' },
  { value: 'time_series', label: 'algorithms.tasks.time_series' },
] as const satisfies readonly { value: TaskType; label: string }[];

export type TaskLabelKey = (typeof TASK_TABS)[number]['label'];

/** Catalogue key of a task's label, or null for a task with no tab. */
export function taskLabelKey(task: TaskType): TaskLabelKey | null {
  return TASK_TABS.find((t) => t.value === task)?.label ?? null;
}

export function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

/** Draft entries from a stored selection. The new `models` list is
 *  authoritative; the legacy `single` / `compare` + `include` shapes
 *  pre-select their models in Automatic mode. */
export function entriesFromSelection(sel: ModelSelection): ModelSelectionEntry[] {
  if (sel.models && sel.models.length > 0) {
    return sel.models.map((m) => ({
      id: m.id,
      ...(m.recipe ? { recipe: { ...m.recipe } } : {}),
      mode: m.mode === 'manual' ? 'manual' : 'auto',
      params: { ...(m.params ?? {}) },
      ...(m.tuning && m.tuning.method !== 'none' ? { tuning: { ...m.tuning } } : {}),
    }));
  }
  const ids =
    sel.mode === 'compare' ? (sel.include ?? []) : sel.model_id ? [sel.model_id] : [];
  return ids.map((id) => ({ id, mode: 'auto' as const, params: {} }));
}

/** The selection persisted by "Train": always `compare` with `models`.
 *  Auto entries carry no params; manual entries only the changed ones.
 *  `forecast` (time series only) and `validation` (classification /
 *  regression only) are stored as given. */
export function selectionFromEntries(
  base: ModelSelection,
  entries: ModelSelectionEntry[],
  forecast?: ForecastSettings,
  validation?: ValidationSettings,
): ModelSelection {
  const next: ModelSelection = {
    mode: 'compare',
    models: entries.map((e) => ({
      id: e.id,
      ...(e.recipe ? { recipe: { ...e.recipe } } : {}),
      mode: e.mode,
      params: e.mode === 'manual' ? { ...e.params } : {},
      ...(e.tuning && e.tuning.method !== 'none' ? { tuning: { ...e.tuning } } : {}),
    })),
  };
  if (base.n_select !== undefined) next.n_select = base.n_select;
  if (base.sort !== undefined) next.sort = base.sort;
  if (base.recipe_variants && base.recipe_variants.length > 0) next.recipe_variants = base.recipe_variants;
  if (forecast) next.forecast = { ...forecast };
  if (validation) next.validation = { ...validation };
  if (base.llm && base.llm.candidates.length > 0) next.llm = base.llm;
  if (base.automl) next.automl = base.automl;
  if (base.imbalance) next.imbalance = base.imbalance;
  // Model breadth (neural networks, custom metrics, own estimators) is chosen in its own card.
  if (base.neural === true) next.neural = true;
  if (Array.isArray(base.custom_metrics) && base.custom_metrics.length > 0) next.custom_metrics = base.custom_metrics;
  if (Array.isArray(base.custom_estimators) && base.custom_estimators.length > 0) next.custom_estimators = base.custom_estimators;
  return next;
}

/** A short list of reliable, quick algorithms per task, for someone who does not know which to pick. */
const RECOMMENDED: Partial<Record<TaskType, readonly string[]>> = {
  classification: ['lr', 'rf', 'gbc'],
  regression: ['lr', 'rf', 'gbr'],
  clustering: ['kmeans'],
  anomaly: ['iforest'],
};

/** The recommended algorithms that this task's catalogue really has, in order. */
export function recommendedIds(task: TaskType, models: readonly { id: string }[]): string[] {
  return (RECOMMENDED[task] ?? []).filter((id) => models.some((m) => m.id === id));
}

export interface ModelGroup {
  family: string;
  models: ModelCard[];
}

export function groupModels(models: ModelCard[], query: string): ModelGroup[] {
  const q = query.trim().toLowerCase();
  const groups = new Map<string, ModelCard[]>();
  for (const m of models) {
    if (q && !m.name.toLowerCase().includes(q) && !m.id.toLowerCase().includes(q)) continue;
    const family = m.family || 'Other';
    const list = groups.get(family) ?? [];
    list.push(m);
    groups.set(family, list);
  }
  return [...groups.entries()]
    .map(([family, list]) => ({ family, models: list }))
    .sort((a, b) => Number(a.family === 'Other') - Number(b.family === 'Other'));
}

export function splitParameters(params: ModelParameterCard[]): {
  primary: ModelParameterCard[];
  advanced: ModelParameterCard[];
} {
  return {
    primary: params.filter((p) => p.group === 'Search space'),
    advanced: params.filter((p) => p.group !== 'Search space'),
  };
}

const PY_LITERALS: Record<string, string> = { None: 'null', True: 'true', False: 'false' };

/** Parse a free-text value as a JSON literal (Python `None` / `True` /
 *  `False` accepted), falling back to the raw string. */
export function parseLiteral(raw: string): unknown {
  const t = raw.trim();
  try {
    return JSON.parse(PY_LITERALS[t] ?? t);
  } catch {
    return raw;
  }
}

export function formatLiteral(v: unknown): string {
  if (v === null || v === undefined) return '';
  return typeof v === 'string' ? v : JSON.stringify(v);
}

export interface TrainError {
  message: string;
  modelId: string | null;
  param: string | null;
}

/** Pull the offending model / parameter out of a backend 422 detail like
 *  `model 'rf' parameter 'n_estimators': expected an integer`. */
export function parseTrainError(err: unknown): TrainError | null {
  if (!err) return null;
  const e = err as { response?: { data?: { detail?: unknown } }; message?: string };
  const detail = e.response?.data?.detail;
  const raw = typeof detail === 'string' ? detail : (e.message ?? String(err));
  const parsed = parseApiError(err);
  const pm = parsed.params.model_id;
  const pp = parsed.params.param;
  const m = /model '([^']+)'(?: parameter '([^']+)')?/.exec(raw);
  const localized = localizeError(err);
  return {
    // Known codes read in the interface language; a server sentence without a code is
    // kept; a request that never got one says what happened, not "status code 502".
    message: localized.known || typeof detail !== 'string' ? localized.message : raw,
    modelId: typeof pm === 'string' ? pm : (m?.[1] ?? null),
    param: typeof pp === 'string' ? pp : (m?.[2] ?? null),
  };
}

export type TuningDisabledKey =
  | 'algorithms.tuningDisabled.taskUnsupported'
  | 'algorithms.tuningDisabled.loadFailed'
  | 'algorithms.tuningDisabled.noSearchSpace'
  | 'algorithms.tuningDisabled.allManual';

/** Why tuning cannot be offered for an algorithm (an `experiments` catalogue
 *  key), or null when it can. While the catalogue card is still loading the
 *  row stays available. */
export function tuningDisabledReason(
  task: TaskType,
  hyperparameters: ModelParameterCard[] | undefined,
  entry: ModelSelectionEntry,
  loadFailed = false,
): TuningDisabledKey | null {
  if (task !== 'classification' && task !== 'regression') {
    return 'algorithms.tuningDisabled.taskUnsupported';
  }
  if (loadFailed) return 'algorithms.tuningDisabled.loadFailed';
  if (!hyperparameters) return null;
  const searched = hyperparameters.filter((p) => p.group === 'Search space');
  if (searched.length === 0) return 'algorithms.tuningDisabled.noSearchSpace';
  if (entry.mode === 'manual' && searched.every((p) => p.name in entry.params)) {
    return 'algorithms.tuningDisabled.allManual';
  }
  return null;
}

/** `experiments` catalogue key of the reason training is not possible yet, or null. */
export function trainBlocker(
  task: TaskType,
  selection: ModelSelection,
  datasetRows: number | null | undefined,
):
  | 'algorithms.step.reasonNone'
  | 'algorithms.step.reasonSeries'
  | 'algorithms.step.reasonValidation'
  | 'algorithms.step.reasonSpace'
  | null {
  // A mode other than Manual picks the algorithms itself.
  const picked = selection.automl !== undefined && selection.automl.mode !== 'manual';
  if (!picked && entriesFromSelection(selection).length === 0) return 'algorithms.step.reasonNone';
  if (
    task === 'time_series' &&
    datasetRows != null &&
    datasetRows < minRowsForForecast(resolveForecast(selection.forecast))
  ) {
    return 'algorithms.step.reasonSeries';
  }
  if (
    hasValidationSettings(task) &&
    validationProblem(resolveValidation(selection.validation, task)) !== null
  ) {
    return 'algorithms.step.reasonValidation';
  }
  if (entriesFromSelection(selection).some((e) => e.tuning?.space && validateSpace(e.tuning.space).length > 0)) {
    return 'algorithms.step.reasonSpace';
  }
  return null;
}
