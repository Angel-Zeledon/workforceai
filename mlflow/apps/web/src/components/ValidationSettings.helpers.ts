import type { CvFoldStrategy, PipelineSpecStep, TaskType, ValidationSettings } from '@/api/types';

/** Mirrors services/api/pycaret_server/api/cv_settings.py. */
export const CV_FOLDS_RANGE = { min: 2, max: 20 } as const;
/** The engine's default fold count for classification / regression. */
export const DEFAULT_CV_FOLDS = 10;
export const GROUP_STRATEGIES: readonly CvFoldStrategy[] = ['groupkfold', 'stratifiedgroupkfold'];
/** Out-of-time validation: the most recent rows (by a date column) are the test. */
export const TIME_HOLDOUT: CvFoldStrategy = 'time_holdout';

const STRATEGIES: Partial<Record<TaskType, readonly CvFoldStrategy[]>> = {
  classification: ['stratifiedkfold', 'kfold', 'groupkfold', 'stratifiedgroupkfold', 'time_holdout'],
  regression: ['kfold', 'groupkfold', 'time_holdout'],
};

/** Tasks that get the cross-validation settings card (not time series: its
 *  folds follow time order and live in the forecast settings). */
export function hasValidationSettings(task: TaskType): boolean {
  return task in STRATEGIES;
}

export function strategiesFor(task: TaskType): readonly CvFoldStrategy[] {
  return STRATEGIES[task] ?? [];
}

export function isGroupStrategy(s: CvFoldStrategy | undefined): boolean {
  return s !== undefined && GROUP_STRATEGIES.includes(s);
}

export function defaultStrategy(task: TaskType): CvFoldStrategy {
  return task === 'classification' ? 'stratifiedkfold' : 'kfold';
}

export interface ResolvedValidation {
  fold: number;
  fold_strategy: CvFoldStrategy;
  fold_groups?: string;
  time_column?: string;
  drop_rare_classes?: boolean;
  drop_text_target?: boolean;
}

/** Stored settings with the engine defaults filled in. */
export function resolveValidation(
  v: ValidationSettings | undefined,
  task: TaskType,
): ResolvedValidation {
  return {
    fold: v?.fold ?? DEFAULT_CV_FOLDS,
    fold_strategy: v?.fold_strategy ?? defaultStrategy(task),
    ...(v?.fold_groups ? { fold_groups: v.fold_groups } : {}),
    ...(v?.time_column ? { time_column: v.time_column } : {}),
    ...(v?.drop_rare_classes ? { drop_rare_classes: true } : {}),
    ...(v?.drop_text_target ? { drop_text_target: true } : {}),
  };
}

/** Pick (or clear) the group column. Picking one moves a plain strategy to its
 *  group counterpart; clearing it moves a group strategy back. */
export function withGroupColumn(
  v: ResolvedValidation,
  column: string,
  task: TaskType,
): ResolvedValidation {
  if (!column) {
    const fold_strategy = isGroupStrategy(v.fold_strategy) ? defaultStrategy(task) : v.fold_strategy;
    return {
      fold: v.fold,
      fold_strategy,
      ...(v.time_column ? { time_column: v.time_column } : {}),
      ...(v.drop_rare_classes ? { drop_rare_classes: true } : {}),
      ...(v.drop_text_target ? { drop_text_target: true } : {}),
    };
  }
  const fold_strategy = isGroupStrategy(v.fold_strategy)
    ? v.fold_strategy
    : task === 'classification' && v.fold_strategy === 'stratifiedkfold'
      ? 'stratifiedgroupkfold'
      : 'groupkfold';
  // Groups and the date split are two ways of keeping test rows apart: one at a time.
  const rest: ResolvedValidation = { ...v };
  delete rest.time_column;
  return { ...rest, fold_groups: column, fold_strategy };
}

/** Choose a fold strategy. Leaving the date split drops its column; choosing it
 *  drops the group column (the two can't be combined). */
export function withStrategy(
  v: ResolvedValidation,
  strategy: CvFoldStrategy,
  dateCandidates: string[] = [],
): ResolvedValidation {
  if (strategy === TIME_HOLDOUT) {
    const rest: ResolvedValidation = { ...v };
    delete rest.fold_groups;
    const time_column = v.time_column ?? dateCandidates[0];
    return { ...rest, fold_strategy: strategy, ...(time_column ? { time_column } : {}) };
  }
  const rest: ResolvedValidation = { ...v };
  delete rest.time_column;
  return { ...rest, fold_strategy: strategy };
}

/** The date split with no column picked yet. */
export function withoutTimeColumn(v: ResolvedValidation): ResolvedValidation {
  const rest: ResolvedValidation = { ...v };
  delete rest.time_column;
  return rest;
}

/** Switch to the date split on `column` (the one-click suggestion). */
export function withTimeHoldout(v: ResolvedValidation, column: string): ResolvedValidation {
  return { ...withStrategy(v, TIME_HOLDOUT), time_column: column };
}

/** Why these settings can't train yet (an `experiments` catalogue key), or null. */
export function validationProblem(
  v: ResolvedValidation,
):
  | 'validation.needsGroupColumn'
  | 'validation.needsGroupStrategy'
  | 'validation.needsTimeColumn'
  | null {
  if (v.fold_strategy === TIME_HOLDOUT && !v.time_column) return 'validation.needsTimeColumn';
  if (isGroupStrategy(v.fold_strategy) && !v.fold_groups) return 'validation.needsGroupColumn';
  if (v.fold_groups && !isGroupStrategy(v.fold_strategy)) return 'validation.needsGroupStrategy';
  return null;
}

/** Columns that may hold the groups: not the target, not used by an enabled step. */
export function groupColumnCandidates(
  columns: string[],
  target: string | null,
  steps: PipelineSpecStep[],
): string[] {
  const used = new Set(steps.filter((s) => s.enabled).flatMap((s) => s.columns));
  return columns.filter((c) => c !== target && !used.has(c));
}
