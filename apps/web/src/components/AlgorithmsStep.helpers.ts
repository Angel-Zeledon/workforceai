import type {
  ForecastSettings,
  ModelCard,
  ModelParameterCard,
  ModelSelection,
  ModelSelectionEntry,
  TaskType,
} from '@/api/types';

export const TASK_TABS: { value: TaskType; label: string }[] = [
  { value: 'classification', label: 'Classification' },
  { value: 'regression', label: 'Regression' },
  { value: 'clustering', label: 'Clustering' },
  { value: 'anomaly', label: 'Anomaly' },
  { value: 'time_series', label: 'Time series' },
];

export function taskLabel(task: TaskType): string {
  return TASK_TABS.find((t) => t.value === task)?.label ?? task;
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
 *  `forecast` (time series only) is stored as given. */
export function selectionFromEntries(
  base: ModelSelection,
  entries: ModelSelectionEntry[],
  forecast?: ForecastSettings,
): ModelSelection {
  const next: ModelSelection = {
    mode: 'compare',
    models: entries.map((e) => ({
      id: e.id,
      mode: e.mode,
      params: e.mode === 'manual' ? { ...e.params } : {},
      ...(e.tuning && e.tuning.method !== 'none' ? { tuning: { ...e.tuning } } : {}),
    })),
  };
  if (base.n_select !== undefined) next.n_select = base.n_select;
  if (base.sort !== undefined) next.sort = base.sort;
  if (forecast) next.forecast = { ...forecast };
  return next;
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
  const message = typeof detail === 'string' ? detail : (e.message ?? String(err));
  const m = /model '([^']+)'(?: parameter '([^']+)')?/.exec(message);
  return { message, modelId: m?.[1] ?? null, param: m?.[2] ?? null };
}

/** Why tuning cannot be offered for an algorithm, or null when it can.
 *  While the catalogue card is still loading the row stays available. */
export function tuningDisabledReason(
  task: TaskType,
  hyperparameters: ModelParameterCard[] | undefined,
  entry: ModelSelectionEntry,
  loadFailed = false,
): string | null {
  if (task !== 'classification' && task !== 'regression') {
    return 'Tuning is available for classification and regression.';
  }
  if (loadFailed) return "Couldn't load this algorithm's parameters.";
  if (!hyperparameters) return null;
  const searched = hyperparameters.filter((p) => p.group === 'Search space');
  if (searched.length === 0) return 'This algorithm has no search space to tune.';
  if (entry.mode === 'manual' && searched.every((p) => p.name in entry.params)) {
    return 'Every searchable parameter is set manually.';
  }
  return null;
}
