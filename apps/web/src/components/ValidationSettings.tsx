/**
 * Cross-validation settings of a classification / regression pipeline
 * (Algorithms step): number of folds, how rows are split into folds, and an
 * optional group column that keeps related rows (a patient, a store, a user)
 * together. Each field explains itself in a "?" tooltip. Not shown for time
 * series, whose folds follow time order (see `ForecastSettings`).
 */

import { Layers } from 'lucide-react';
import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { CvFoldStrategy, TaskType, ValidationSettings as ValidationSettingsValue } from '@/api/types';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import { IntBox } from './ForecastSettings';
import {
  CV_FOLDS_RANGE,
  DEFAULT_CV_FOLDS,
  resolveValidation,
  strategiesFor,
  validationProblem,
  withGroupColumn,
} from './ValidationSettings.helpers';
import { WithHelp } from '@/components/ui/HelpTip';

const STRATEGY_KEY = {
  stratifiedkfold: 'validation.strategies.stratifiedkfold',
  kfold: 'validation.strategies.kfold',
  groupkfold: 'validation.strategies.groupkfold',
  stratifiedgroupkfold: 'validation.strategies.stratifiedgroupkfold',
} as const satisfies Record<CvFoldStrategy, string>;

export interface ValidationSettingsProps {
  task: TaskType;
  value: ValidationSettingsValue | undefined;
  onChange: (next: ValidationSettingsValue) => void;
  /** Columns that may hold the groups (not the target, not used by a step). */
  groupColumns?: string[];
  disabled?: boolean;
}

export function ValidationSettings({
  task,
  value,
  onChange,
  groupColumns = [],
  disabled,
}: ValidationSettingsProps) {
  const { t } = useTranslation('experiments');
  const foldId = useId();
  const strategyId = useId();
  const groupId = useId();
  const v = resolveValidation(value, task);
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
            onChange={(s) => onChange({ ...v, fold_strategy: s as CvFoldStrategy })}
            options={strategiesFor(task).map((s) => ({ value: s, label: t(STRATEGY_KEY[s]) }))}
          />
        </div>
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
      </div>
      {problem ? (
        <p className="mt-2 text-[12px] text-danger-600 dark:text-danger-500" role="alert">
          {t(problem)}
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
