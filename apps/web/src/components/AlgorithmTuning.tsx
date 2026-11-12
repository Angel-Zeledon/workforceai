import { useId, useState } from 'react';
import type { ModelSelectionEntry, TuningConfig, TuningMethod } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';

/** Mirrors services/api/pycaret_server/tuning_limits.py. */
export const DEFAULT_TUNING_ITER = 10;
export const DEFAULT_TUNING_FOLDS = 5;
export const TUNING_ITER_RANGE = { min: 1, max: 200 } as const;
export const TUNING_FOLDS_RANGE = { min: 2, max: 10 } as const;
export const MAX_GRID_COMBINATIONS = 500;

const inputCls =
  'w-16 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export interface AlgorithmTuningProps {
  name: string;
  entry: ModelSelectionEntry;
  onChange: (next: ModelSelectionEntry) => void;
  /** Why tuning is unavailable for this algorithm; null when it is available. */
  disabledReason: string | null;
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
}: {
  id: string;
  value: number;
  low: number;
  high: number;
  onCommit: (n: number) => void;
}) {
  const [text, setText] = useState<string | null>(null);
  return (
    <input
      id={id}
      type="number"
      min={low}
      max={high}
      className={inputCls}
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

/** Compact "Tuning" row of an algorithm card: None / Random / Grid search. */
export function AlgorithmTuning({ name, entry, onChange, disabledReason }: AlgorithmTuningProps) {
  const itersId = useId();
  const foldsId = useId();
  const tuning = entry.tuning;
  const disabled = disabledReason !== null;
  const method: TuningMethod = disabled ? 'none' : (tuning?.method ?? 'none');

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
    });

  return (
    <div
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-[#f1f1f3] px-3.5 py-2.5 text-[13px] dark:border-ink-800"
      title={disabledReason ?? undefined}
    >
      <span className="flex items-center gap-1.5 font-medium text-ink-700 dark:text-ink-200">
        Tuning
        <InfoTooltip label={`About tuning ${name}`}>
          Searches this algorithm's own hyperparameter ranges after training. Random search tries a
          set number of combinations; grid search tries every combination (at most {MAX_GRID_COMBINATIONS}). Parameters
          you set manually stay fixed and are not searched.
        </InfoTooltip>
      </span>
      <SegmentedControl
        aria-label={`${name} tuning`}
        className="!p-0.5 !text-xs font-medium"
        value={method}
        onChange={setMethod}
        options={[
          { value: 'none', label: 'None', disabled },
          { value: 'random', label: 'Random search', disabled, title: disabledReason ?? undefined },
          { value: 'grid', label: 'Grid search', disabled, title: disabledReason ?? undefined },
        ]}
      />
      {method === 'random' && (
        <label htmlFor={itersId} className="flex items-center gap-1.5 text-ink-500">
          Iterations
          <IntBox
            id={itersId}
            value={tuning?.n_iter ?? DEFAULT_TUNING_ITER}
            low={TUNING_ITER_RANGE.min}
            high={TUNING_ITER_RANGE.max}
            onCommit={(n) => update({ method, folds: tuning?.folds, n_iter: n })}
          />
        </label>
      )}
      {method !== 'none' && (
        <label htmlFor={foldsId} className="flex items-center gap-1.5 text-ink-500">
          CV folds
          <IntBox
            id={foldsId}
            value={tuning?.folds ?? DEFAULT_TUNING_FOLDS}
            low={TUNING_FOLDS_RANGE.min}
            high={TUNING_FOLDS_RANGE.max}
            onCommit={(n) => update({ method, n_iter: tuning?.n_iter, folds: n })}
          />
        </label>
      )}
      {disabled && <span className="text-ink-400">{disabledReason}</span>}
    </div>
  );
}
