/**
 * Cross-validation settings of a classification / regression pipeline
 * (Algorithms step): number of folds, how rows are split into folds, and an
 * optional group column that keeps related rows (a patient, a store, a user)
 * together. "Most recent dates" tests on the latest rows of a date column
 * (out-of-time validation); when the data has a date column and the split is
 * random, a callout offers it in one click. Each field explains itself in a
 * "?" tooltip. Not shown for time series, whose folds follow time order (see
 * `ForecastSettings`).
 */

import { CalendarClock, Layers } from 'lucide-react';
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { CvFoldStrategy, TaskType, ValidationSettings as ValidationSettingsValue } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import { IntBox } from './ForecastSettings';
import {
  CV_FOLDS_RANGE,
  defaultStrategy,
  DEFAULT_CV_FOLDS,
  resolveValidation,
  strategiesFor,
  TIME_HOLDOUT,
  validationProblem,
  withGroupColumn,
  withStrategy,
  withoutTimeColumn,
  withTimeHoldout,
} from './ValidationSettings.helpers';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';

const STRATEGY_KEY = {
  stratifiedkfold: 'validation.strategies.stratifiedkfold',
  kfold: 'validation.strategies.kfold',
  groupkfold: 'validation.strategies.groupkfold',
  stratifiedgroupkfold: 'validation.strategies.stratifiedgroupkfold',
  time_holdout: 'validation.strategies.time_holdout',
} as const satisfies Record<CvFoldStrategy, string>;

export interface ValidationSettingsProps {
  task: TaskType;
  value: ValidationSettingsValue | undefined;
  onChange: (next: ValidationSettingsValue) => void;
  /** Columns that may hold the groups (not the target, not used by a step). */
  groupColumns?: string[];
  /** Columns that look like dates: offered for the date split, first one suggested. */
  dateCandidates?: string[];
  /** Every column that may be the date column (not the target). */
  dateColumns?: string[];
  disabled?: boolean;
}

export function ValidationSettings({
  task,
  value,
  onChange,
  groupColumns = [],
  dateCandidates = [],
  dateColumns = [],
  disabled,
}: ValidationSettingsProps) {
  const { t } = useTranslation('experiments');
  const foldId = useId();
  const strategyId = useId();
  const groupId = useId();
  const timeId = useId();
  const v = resolveValidation(value, task);
  const isTime = v.fold_strategy === TIME_HOLDOUT;
  // Likely date columns first; a stored column the data no longer has stays visible.
  const timeColumns = [
    ...new Set([
      ...(v.time_column ? [v.time_column] : []),
      ...dateCandidates,
      ...dateColumns,
    ]),
  ];
  const suggested = !isTime && !v.fold_groups ? dateCandidates[0] : undefined;
  const problem = validationProblem(v);
  // A stored column the dataset no longer offers stays visible so it can be cleared.
  const columns =
    v.fold_groups && !groupColumns.includes(v.fold_groups)
      ? [v.fold_groups, ...groupColumns]
      : groupColumns;

  return (
    <Card
      className="mb-3"
      header={
        <>
          <Layers className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <WithHelp id="terms.cross_validation">{t('validation.title')}</WithHelp>
        </>
      }
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-[13px]">
        <div className="flex items-center gap-1.5">
          <label htmlFor={foldId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('validation.folds')}
          </label>
          <InfoTooltip label={t('validation.foldsAboutAria')}>
            {t('validation.foldsAbout', {
              min: formatInteger(CV_FOLDS_RANGE.min),
              max: formatInteger(CV_FOLDS_RANGE.max),
              fallback: formatInteger(DEFAULT_CV_FOLDS),
            })}
          </InfoTooltip>
          <IntBox
            id={foldId}
            value={v.fold}
            low={CV_FOLDS_RANGE.min}
            high={CV_FOLDS_RANGE.max}
            disabled={disabled}
            onCommit={(n) => onChange({ ...v, fold: n })}
          />
        </div>
        <div className="flex min-w-0 items-center gap-1.5">
          <label htmlFor={strategyId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('validation.foldStrategy')}
          </label>
          <InfoTooltip label={t('validation.foldStrategyAboutAria')}>
            {t('validation.foldStrategyAbout')}
          </InfoTooltip>
          <Select
            id={strategyId}
            className="w-48 max-w-full"
            value={v.fold_strategy}
            disabled={disabled}
            onChange={(s) => onChange(withStrategy(v, s as CvFoldStrategy, dateCandidates))}
            options={strategiesFor(task).map((s) => ({ value: s, label: t(STRATEGY_KEY[s]) }))}
          />
        </div>
        {isTime ? (
          <div className="flex min-w-0 items-center gap-1.5">
            <label htmlFor={timeId} className="font-medium text-ink-700 dark:text-ink-200">
              {t('validation.timeColumn')}
            </label>
            <HelpTip id="terms.out_of_time" />
            <Select
              id={timeId}
              className="w-44 max-w-full"
              value={v.time_column ?? ''}
              disabled={disabled}
              onChange={(c) => onChange(c ? withTimeHoldout(v, c) : withoutTimeColumn(v))}
              options={[
                { value: '', label: t('validation.pickTimeColumn') },
                ...timeColumns.map((c) => ({ value: c, label: c })),
              ]}
            />
          </div>
        ) : (
          <div className="flex min-w-0 items-center gap-1.5">
            <label htmlFor={groupId} className="font-medium text-ink-700 dark:text-ink-200">
              {t('validation.groupColumn')}
            </label>
            <InfoTooltip label={t('validation.groupColumnAboutAria')}>
              {t('validation.groupColumnAbout')}
            </InfoTooltip>
            <Select
              id={groupId}
              className="w-44 max-w-full"
              value={v.fold_groups ?? ''}
              disabled={disabled}
              onChange={(c) => onChange(withGroupColumn(v, c, task))}
              options={[
                { value: '', label: t('validation.noGroups') },
                ...columns.map((c) => ({ value: c, label: c })),
              ]}
            />
          </div>
        )}
      </div>
      {suggested && (
        <div
          className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-[9px] border border-accent-200 bg-accent-50 px-3 py-2 text-[12.5px] text-ink-700 dark:border-accent-900 dark:bg-accent-950/40 dark:text-ink-200"
          role="note"
        >
          <CalendarClock className="h-4 w-4 shrink-0 text-accent-600 dark:text-accent-400" aria-hidden />
          <span className="min-w-0 flex-1">{t('validation.dateSuggestion', { column: suggested })}</span>
          <Button
            variant="secondary"
            disabled={disabled}
            onClick={() => onChange(withTimeHoldout(v, suggested))}
          >
            {t('validation.useDates')}
          </Button>
        </div>
      )}
      {problem ? (
        <p className="mt-2 text-[12px] text-danger-600 dark:text-danger-500" role="alert">
          {t(problem)}
        </p>
      ) : isTime && v.time_column ? (
        <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">
          {t('validation.timeNote', { column: v.time_column })}{' '}
          <button
            type="button"
            className="font-medium text-accent-700 underline-offset-2 hover:underline disabled:opacity-50 dark:text-accent-400"
            disabled={disabled}
            onClick={() => onChange(withStrategy(v, defaultStrategy(task)))}
          >
            {t('validation.useRandomSplit')}
          </button>
        </p>
      ) : (
        v.fold_groups && (
          <p className="mt-2 text-[12px] text-ink-500 dark:text-ink-400">
            {t('validation.groupNote', { column: v.fold_groups })}
          </p>
        )
      )}
    </Card>
  );
}
