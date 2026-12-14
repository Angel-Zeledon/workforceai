import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { HpoParam, ModelSelectionEntry, TuningConfig, TuningLimits, TuningMethod } from '@/api/types';
import { HpoSpaceEditor } from '@/components/HpoSpaceEditor';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';
import { DEFAULT_HPO_SAMPLER, HPO_PRUNERS, HPO_SAMPLERS, prunerValue } from './hpoChoices';

const inputCls =
  'w-16 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export interface AlgorithmTuningProps {
  name: string;
  entry: ModelSelectionEntry;
  onChange: (next: ModelSelectionEntry) => void;
  /** Why tuning is unavailable for this algorithm; null when it is available. */
  disabledReason: string | null;
  /** Whether the server can run the optimization engine (`hpo`). */
  smartAvailable?: boolean;
  /** Server limits and defaults (from the model card); controls stay disabled until known. */
  limits?: TuningLimits;
  /** Option counts per searchable parameter (model card `tuning_grid.sizes`). */
  gridSizes?: Record<string, number>;
  /** The model's default search space (model card `hpo_space`); enables editing the ranges of smart search. */
  hpoSpace?: HpoParam[];
}

/** Combinations an exhaustive grid would try: the same product the server checks,
 *  without the parameters the user fixed by hand. */
// eslint-disable-next-line react-refresh/only-export-components
export function gridCombinations(sizes: Record<string, number>, fixed: string[]): number {
  const skip = new Set(fixed);
  let total = 1;
  for (const [name, n] of Object.entries(sizes)) {
    if (!skip.has(name)) total *= Math.max(n, 1);
  }
  return total;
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

/** Compact "Tuning" row of an algorithm card: None / Random / Grid / Smart (optimization engine) search. */
export function AlgorithmTuning({
  name,
  entry,
  onChange,
  disabledReason,
  smartAvailable = false,
  limits,
  gridSizes,
  hpoSpace,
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
  const smartDisabled = inert || !smartAvailable;
  const hpoLike = method === 'hpo' || method === 'optuna';
  const samplerId = useId();
  const prunerId = useId();
  const fixedNames = entry.mode === 'manual' ? Object.keys(entry.params) : [];
  const combos = gridSizes ? gridCombinations(gridSizes, fixedNames) : null;
  // Smart search: the edited ranges, else the model's defaults minus what the user fixed by hand.
  const searchSpace = tuning?.space ?? (hpoSpace ?? []).filter((p) => !fixedNames.includes(p.name));
  const gridTooBig =
    !inert && method === 'grid' && limits && combos !== null && combos > limits.max_grid_combinations;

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
      ...(m === 'optuna' || m === 'hpo'
        ? {
            n_trials: tuning?.n_trials ?? limits.n_trials.default,
            timeout: tuning?.timeout ?? limits.timeout_s.default,
          }
        : {}),
      ...(m === 'hpo' ? { sampler: tuning?.sampler ?? DEFAULT_HPO_SAMPLER } : {}),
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
            value: 'hpo',
            label: t('algorithms.tuning.smart'),
            disabled: smartDisabled,
            title: disabledReason ?? (smartAvailable ? undefined : t('algorithms.tuning.smartUnavailable')),
          },
          // Stored pipelines from before the optimization engine keep showing their Bayesian search.
          ...(method === 'optuna'
            ? [{ value: 'optuna' as const, label: t('algorithms.tuning.bayesian'), disabled: false }]
            : []),
        ]}
      />
      {limits && method === 'random' && (
        <span className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
          <label htmlFor={itersId} className="flex items-center gap-1.5">
            {t('algorithms.tuning.iterations')}
            <IntBox
              id={itersId}
              value={tuning?.n_iter ?? limits.n_iter.default}
              low={limits.n_iter.min}
              high={limits.n_iter.max}
              onCommit={(n) => update({ ...tuning, method, n_iter: n })}
            />
          </label>
          <HelpTip id="analysis.tuneIterations" />
        </span>
      )}
      {limits && hpoLike && (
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
      {limits && hpoLike && (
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
      {limits && method === 'hpo' && (
        <>
          <span className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
            <label htmlFor={samplerId}>{t('algorithms.tuning.sampler')}</label>
            <select
              id={samplerId}
              className={`${inputCls} !w-auto`}
              value={tuning?.sampler ?? DEFAULT_HPO_SAMPLER}
              onChange={(e) => update({ ...tuning, method, sampler: e.target.value })}
            >
              {HPO_SAMPLERS.map((name) => (
                <option key={name} value={name}>
                  {t(`algorithms.tuning.samplers.${name}`)}
                </option>
              ))}
            </select>
            <HelpTip id="runs.hpoSampler" />
          </span>
          <span className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
            <label htmlFor={prunerId}>{t('algorithms.tuning.pruner')}</label>
            <select
              id={prunerId}
              className={`${inputCls} !w-auto`}
              value={tuning?.pruner ?? 'none'}
              onChange={(e) => update({ ...tuning, method, pruner: prunerValue(e.target.value) })}
            >
              {HPO_PRUNERS.map((name) => (
                <option key={name} value={name}>
                  {t(`algorithms.tuning.pruners.${name}`)}
                </option>
              ))}
            </select>
            <HelpTip id="runs.hpoPruner" />
          </span>
        </>
      )}
      {limits && method !== 'none' && (
        <span className="flex items-center gap-1.5 text-ink-500 dark:text-ink-400">
          <label htmlFor={foldsId} className="flex items-center gap-1.5">
            {t('algorithms.tuning.folds')}
            <IntBox
              id={foldsId}
              value={tuning?.folds ?? limits.folds.default}
              low={limits.folds.min}
              high={limits.folds.max}
              onCommit={(n) => update({ ...tuning, method, folds: n })}
            />
          </label>
          <HelpTip id="terms.cross_validation" />
        </span>
      )}
      {limits && method === 'hpo' && searchSpace.length > 0 && (
        <details className="basis-full" data-testid="hpo-ranges">
          <summary className="cursor-pointer select-none text-xs font-medium text-accent-700 dark:text-accent-300">
            {t('algorithms.tuning.ranges', { count: searchSpace.length })}
            {tuning?.space ? ` (${t('algorithms.tuning.rangesEdited')})` : ''}
          </summary>
          <div className="mt-2 space-y-2">
            <p className="flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
              {t('algorithms.tuning.rangesHint')}
              <HelpTip id="runs.hpoRanges" />
            </p>
            <HpoSpaceEditor
              rangesOnly
              legend={t('algorithms.tuning.rangesLegend', { name })}
              space={searchSpace}
              onChange={(space) => update({ ...tuning, method, space })}
            />
            {tuning?.space && (
              <button
                type="button"
                className="text-xs font-medium text-accent-600 underline underline-offset-2 dark:text-accent-400"
                onClick={() => {
                  const { space: _drop, ...rest } = tuning;
                  void _drop;
                  update({ ...rest, method });
                }}
              >
                {t('algorithms.tuning.rangesReset')}
              </button>
            )}
          </div>
        </details>
      )}
      {limits && method === 'grid' && combos !== null && (
        <span
          className={`basis-full text-xs ${gridTooBig ? 'text-amber-700 dark:text-amber-400' : 'text-ink-500 dark:text-ink-400'}`}
          role={gridTooBig ? 'alert' : undefined}
          data-testid="grid-size"
        >
          {gridTooBig
            ? t('algorithms.tuning.gridTooBig', {
                count: formatInteger(combos),
                max: formatInteger(limits.max_grid_combinations),
                trials: formatInteger(limits.grid_fallback_iter),
              })
            : t('algorithms.tuning.gridSize', { count: formatInteger(combos) })}
          {gridTooBig && (
            <button
              type="button"
              className="ml-2 font-medium text-accent-600 underline underline-offset-2 dark:text-accent-400"
              onClick={() =>
                update({
                  method: 'random',
                  folds: tuning?.folds ?? limits.folds.default,
                  n_iter: limits.grid_fallback_iter,
                })
              }
            >
              {t('algorithms.tuning.useRandom', { trials: formatInteger(limits.grid_fallback_iter) })}
            </button>
          )}
        </span>
      )}
      {disabled && <span className="text-ink-500 dark:text-ink-400">{disabledReason}</span>}
      {/* Disabled options never expose their `title` to keyboard or touch users, so
          the reason smart search is unavailable is also shown as text. */}
      {!inert && !smartAvailable && method !== 'optuna' && (
        <span className="text-xs text-ink-500 dark:text-ink-400">{t('algorithms.tuning.smartUnavailable')}</span>
      )}
    </div>
  );
}
