import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ModelSelectionEntry, TuningConfig, TuningMethod } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { formatInteger } from '@/i18n/format';

/** Mirrors services/api/pycaret_server/tuning_limits.py. */
export const DEFAULT_TUNING_ITER = 10;
export const DEFAULT_TUNING_FOLDS = 5;
export const TUNING_ITER_RANGE = { min: 1, max: 200 } as const;
export const TUNING_FOLDS_RANGE = { min: 2, max: 10 } as const;
export const MAX_GRID_COMBINATIONS = 500;
export const DEFAULT_TUNING_TRIALS = 20;
export const TUNING_TRIALS_RANGE = { min: 1, max: 200 } as const;
export const DEFAULT_TUNING_TIMEOUT_S = 600;
export const TUNING_TIMEOUT_RANGE = { min: 10, max: 3600 } as const;

const inputCls =
  'w-16 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export interface AlgorithmTuningProps {
  name: string;
  entry: ModelSelectionEntry;
  onChange: (next: ModelSelectionEntry) => void;
  /** Why tuning is unavailable for this algorithm; null when it is available. */
  disabledReason: string | null;
  /** Whether the server can run Bayesian (optuna) search. */
  bayesianAvailable?: boolean;
}

function clampInt(text: string, low: number, high: number, fallback: number): number {
  const n = Math.round(Number(text));
  if (text.trim() === '' || !Number.isFinite(n)) return fallback;
  return Math.min(high, Math.max(low, n));
}

/** Integer box that lets the user type freely and clamps on blur. */
function IntBox({
  id,
  value,
  low,
  high,
  onCommit,
  wide = false,
}: {
  id: string;
  value: number;
  low: number;
  high: number;
  onCommit: (n: number) => void;
  wide?: boolean;
}) {
  const [text, setText] = useState<string | null>(null);
  return (
    <input
      id={id}
      type="number"
      min={low}
      max={high}
      className={wide ? `${inputCls} !w-20` : inputCls}
      value={text ?? String(value)}
      onChange={(e) => {
        setText(e.target.value);
        const n = Number(e.target.value);
        if (e.target.value.trim() !== '' && Number.isInteger(n) && n >= low && n <= high) onCommit(n);
      }}
      onBlur={() => {
        if (text !== null) onCommit(clampInt(text, low, high, value));
        setText(null);
      }}
    />
  );
}

/** Compact "Tuning" row of an algorithm card: None / Random / Grid / Bayesian search. */
export function AlgorithmTuning({
  name,
  entry,
  onChange,
  disabledReason,
  bayesianAvailable = false,
}: AlgorithmTuningProps) {
  const { t } = useTranslation('experiments');
  const itersId = useId();
  const foldsId = useId();
  const trialsId = useId();
  const timeoutId = useId();
  const tuning = entry.tuning;
  const disabled = disabledReason !== null;
  const method: TuningMethod = disabled ? 'none' : (tuning?.method ?? 'none');
  const bayesianDisabled = disabled || !bayesianAvailable;

  const update = (next: TuningConfig) => {
    if (next.method === 'none') {
      onChange({ id: entry.id, mode: entry.mode, params: entry.params });
    } else {
      onChange({ ...entry, tuning: next });
    }
  };
  const setMethod = (m: TuningMethod) =>
    update({
      method: m,
      folds: tuning?.folds ?? DEFAULT_TUNING_FOLDS,
      ...(m === 'random' ? { n_iter: tuning?.n_iter ?? DEFAULT_TUNING_ITER } : {}),
      ...(m === 'optuna'
        ? {
            n_trials: tuning?.n_trials ?? DEFAULT_TUNING_TRIALS,
            timeout: tuning?.timeout ?? DEFAULT_TUNING_TIMEOUT_S,
          }
        : {}),
    });

  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-[#f1f1f3] px-3.5 py-2.5 text-[13px] dark:border-ink-800"
      title={disabledReason ?? undefined}
    >
      <span className="flex items-center gap-1.5 font-medium text-ink-700 dark:text-ink-200">
        {t('algorithms.tuning.label')}
        <InfoTooltip label={t('algorithms.tuning.aboutAria', { name })}>
          {t('algorithms.tuning.about', { max: formatInteger(MAX_GRID_COMBINATIONS) })}
        </InfoTooltip>
      </span>
      <SegmentedControl
        aria-label={t('algorithms.tuning.methodAria', { name })}
        className="!p-0.5 !text-xs font-medium"
        value={method}
        onChange={setMethod}
        options={[
          { value: 'none', label: t('algorithms.tuning.none'), disabled },
          { value: 'random', label: t('algorithms.tuning.random'), disabled, title: disabledReason ?? undefined },
          { value: 'grid', label: t('algorithms.tuning.grid'), disabled, title: disabledReason ?? undefined },
          {
            value: 'optuna',
            label: t('algorithms.tuning.bayesian'),
            disabled: bayesianDisabled,
            title:
              disabledReason ?? (bayesianAvailable ? undefined : t('algorithms.tuning.bayesianUnavailable')),
          },
        ]}
      />
      {method === 'random' && (
        <label htmlFor={itersId} className="flex items-center gap-1.5 text-ink-500">
          {t('algorithms.tuning.iterations')}
          <IntBox
            id={itersId}
            value={tuning?.n_iter ?? DEFAULT_TUNING_ITER}
            low={TUNING_ITER_RANGE.min}
            high={TUNING_ITER_RANGE.max}
            onCommit={(n) => update({ ...tuning, method, n_iter: n })}
          />
        </label>
      )}
      {method === 'optuna' && (
        <span className="flex items-center gap-1.5 text-ink-500">
          <label htmlFor={trialsId}>{t('algorithms.tuning.trials')}</label>
          <IntBox
            id={trialsId}
            value={tuning?.n_trials ?? DEFAULT_TUNING_TRIALS}
            low={TUNING_TRIALS_RANGE.min}
            high={TUNING_TRIALS_RANGE.max}
            onCommit={(n) => update({ ...tuning, method, n_trials: n })}
          />
          <InfoTooltip label={t('algorithms.tuning.trialsAboutAria')}>
            {t('algorithms.tuning.trialsAbout', {
              min: formatInteger(TUNING_TRIALS_RANGE.min),
              max: formatInteger(TUNING_TRIALS_RANGE.max),
              default: formatInteger(DEFAULT_TUNING_TRIALS),
            })}
          </InfoTooltip>
        </span>
      )}
      {method === 'optuna' && (
        <span className="flex items-center gap-1.5 text-ink-500">
          <label htmlFor={timeoutId}>{t('algorithms.tuning.timeout')}</label>
          <IntBox
            id={timeoutId}
            wide
            value={tuning?.timeout ?? DEFAULT_TUNING_TIMEOUT_S}
            low={TUNING_TIMEOUT_RANGE.min}
            high={TUNING_TIMEOUT_RANGE.max}
            onCommit={(n) => update({ ...tuning, method, timeout: n })}
          />
          <InfoTooltip label={t('algorithms.tuning.timeoutAboutAria')}>
            {t('algorithms.tuning.timeoutAbout', {
              min: formatInteger(TUNING_TIMEOUT_RANGE.min),
              max: formatInteger(TUNING_TIMEOUT_RANGE.max),
              default: formatInteger(DEFAULT_TUNING_TIMEOUT_S),
            })}
          </InfoTooltip>
        </span>
      )}
      {method !== 'none' && (
        <label htmlFor={foldsId} className="flex items-center gap-1.5 text-ink-500">
          {t('algorithms.tuning.folds')}
          <IntBox
            id={foldsId}
            value={tuning?.folds ?? DEFAULT_TUNING_FOLDS}
            low={TUNING_FOLDS_RANGE.min}
            high={TUNING_FOLDS_RANGE.max}
            onCommit={(n) => update({ ...tuning, method, folds: n })}
          />
        </label>
      )}
      {disabled && <span className="text-ink-400">{disabledReason}</span>}
    </div>
  );
}
