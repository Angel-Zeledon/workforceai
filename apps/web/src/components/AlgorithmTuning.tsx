import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ModelSelectionEntry, TuningConfig, TuningLimits, TuningMethod } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { formatInteger } from '@/i18n/format';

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
  /** Server limits and defaults (from the model card); controls stay disabled until known. */
  limits?: TuningLimits;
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
  limits,
}: AlgorithmTuningProps) {
  const { t } = useTranslation('experiments');
  const itersId = useId();
  const foldsId = useId();
  const trialsId = useId();
  const timeoutId = useId();
  const tuning = entry.tuning;
  const disabled = disabledReason !== null;
  // Until the model card (and its limits) has loaded, the row is shown but inert.
  const inert = disabled || !limits;
  const method: TuningMethod = disabled ? 'none' : (tuning?.method ?? 'none');
  const bayesianDisabled = inert || !bayesianAvailable;

  const update = (next: TuningConfig) => {
    if (next.method === 'none') {
      onChange({ id: entry.id, mode: entry.mode, params: entry.params });
    } else {
      onChange({ ...entry, tuning: next });
    }
  };
  const setMethod = (m: TuningMethod) => {
    if (!limits) return;
    update({
      method: m,
      folds: tuning?.folds ?? limits.folds.default,
      ...(m === 'random' ? { n_iter: tuning?.n_iter ?? limits.n_iter.default } : {}),
      ...(m === 'optuna'
        ? {
            n_trials: tuning?.n_trials ?? limits.n_trials.default,
            timeout: tuning?.timeout ?? limits.timeout_s.default,
          }
        : {}),
    });
  };

  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-[#f1f1f3] px-3.5 py-2.5 text-[13px] dark:border-ink-800"
      title={disabledReason ?? undefined}
    >
      <span className="flex items-center gap-1.5 font-medium text-ink-700 dark:text-ink-200">
        {t('algorithms.tuning.label')}
        {limits && (
          <InfoTooltip label={t('algorithms.tuning.aboutAria', { name })}>
            {t('algorithms.tuning.about', { max: formatInteger(limits.max_grid_combinations) })}
          </InfoTooltip>
        )}
      </span>
      <SegmentedControl
        aria-label={t('algorithms.tuning.methodAria', { name })}
        // Two columns below `sm` so the four (long, in Spanish) labels wrap
        // instead of overflowing a 375px card; one row from `sm` up.
        className="!p-0.5 !text-xs font-medium grid w-full grid-cols-2 sm:flex sm:w-auto"
        value={method}
        onChange={setMethod}
        options={[
          { value: 'none', label: t('algorithms.tuning.none'), disabled: inert },
          { value: 'random', label: t('algorithms.tuning.random'), disabled: inert, title: disabledReason ?? undefined },
          { value: 'grid', label: t('algorithms.tuning.grid'), disabled: inert, title: disabledReason ?? undefined },
          {
            value: 'optuna',
            label: t('algorithms.tuning.bayesian'),
            disabled: bayesianDisabled,
            title:
              disabledReason ?? (bayesianAvailable ? undefined : t('algorithms.tuning.bayesianUnavailable')),
          },
        ]}
      />
      {limits && method === 'random' && (
        <label htmlFor={itersId} className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
          {t('algorithms.tuning.iterations')}
          <IntBox
            id={itersId}
            value={tuning?.n_iter ?? limits.n_iter.default}
            low={limits.n_iter.min}
            high={limits.n_iter.max}
            onCommit={(n) => update({ ...tuning, method, n_iter: n })}
          />
        </label>
      )}
      {limits && method === 'optuna' && (
        <span className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
          <label htmlFor={trialsId}>{t('algorithms.tuning.trials')}</label>
          <IntBox
            id={trialsId}
            value={tuning?.n_trials ?? limits.n_trials.default}
            low={limits.n_trials.min}
            high={limits.n_trials.max}
            onCommit={(n) => update({ ...tuning, method, n_trials: n })}
          />
          <InfoTooltip label={t('algorithms.tuning.trialsAboutAria')}>
            {t('algorithms.tuning.trialsAbout', {
              min: formatInteger(limits.n_trials.min),
              max: formatInteger(limits.n_trials.max),
              default: formatInteger(limits.n_trials.default),
            })}
          </InfoTooltip>
        </span>
      )}
      {limits && method === 'optuna' && (
        <span className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
          <label htmlFor={timeoutId}>{t('algorithms.tuning.timeout')}</label>
          <IntBox
            id={timeoutId}
            wide
            value={tuning?.timeout ?? limits.timeout_s.default}
            low={limits.timeout_s.min}
            high={limits.timeout_s.max}
            onCommit={(n) => update({ ...tuning, method, timeout: n })}
          />
          <InfoTooltip label={t('algorithms.tuning.timeoutAboutAria')}>
            {t('algorithms.tuning.timeoutAbout', {
              min: formatInteger(limits.timeout_s.min),
              max: formatInteger(limits.timeout_s.max),
              default: formatInteger(limits.timeout_s.default),
            })}
          </InfoTooltip>
        </span>
      )}
      {limits && method !== 'none' && (
        <label htmlFor={foldsId} className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
          {t('algorithms.tuning.folds')}
          <IntBox
            id={foldsId}
            value={tuning?.folds ?? limits.folds.default}
            low={limits.folds.min}
            high={limits.folds.max}
            onCommit={(n) => update({ ...tuning, method, folds: n })}
          />
        </label>
      )}
      {disabled && <span className="text-ink-500 dark:text-ink-400">{disabledReason}</span>}
      {/* Disabled options never expose their `title` to keyboard or touch users, so
          the reason Bayesian search is unavailable is also shown as text. */}
      {!inert && !bayesianAvailable && (
        <span className="text-xs text-ink-500 dark:text-ink-400">{t('algorithms.tuning.bayesianUnavailable')}</span>
      )}
    </div>
  );
}
