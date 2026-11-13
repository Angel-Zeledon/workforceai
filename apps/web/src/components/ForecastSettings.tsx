/**
 * Forecast settings of a time-series pipeline (Algorithms step): forecast
 * horizon, number of cross-validation folds and how the folds' training
 * window moves. Each field explains itself in a "?" tooltip.
 */

import { CalendarRange } from 'lucide-react';
import { useId, useState } from 'react';
import type { FoldStrategy, ForecastSettings as ForecastSettingsValue } from '@/api/types';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import {
  FH_RANGE,
  FORECAST_FOLDS_RANGE,
  NO_DATE_NOTICE,
  minRowsForForecast,
  resolveForecast,
} from './ForecastSettings.helpers';

const inputCls =
  'w-20 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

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
  disabled,
  onCommit,
}: {
  id: string;
  value: number;
  low: number;
  high: number;
  disabled?: boolean;
  onCommit: (n: number) => void;
}) {
  const [text, setText] = useState<string | null>(null);
  return (
    <input
      id={id}
      type="number"
      min={low}
      max={high}
      disabled={disabled}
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

export interface ForecastSettingsProps {
  value: ForecastSettingsValue | undefined;
  onChange: (next: ForecastSettingsValue) => void;
  /** Rows in the dataset, when known — used to warn about a too-short series. */
  rows?: number | null;
  /** Columns that may order the series (every column but the target). */
  dateColumns?: string[];
  /** Of those, the ones that look like dates (offered first). */
  dateCandidates?: string[];
  disabled?: boolean;
}

export function ForecastSettings({
  value,
  onChange,
  rows,
  dateColumns = [],
  dateCandidates = [],
  disabled,
}: ForecastSettingsProps) {
  const fhId = useId();
  const foldId = useId();
  const dateId = useId();
  const f = resolveForecast(value);
  const needed = minRowsForForecast(f);
  const tooShort = rows != null && rows < needed;
  const auto = !f.date_column;
  const others = dateColumns.filter((c) => !dateCandidates.includes(c));

  return (
    <Card
      className="mb-3"
      header={
        <>
          <CalendarRange className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span>Forecast settings</span>
        </>
      }
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-[13px]">
        <div className="flex items-center gap-1.5">
          <label htmlFor={dateId} className="font-medium text-ink-700 dark:text-ink-200">
            Date column
          </label>
          <InfoTooltip label="About the date column">
            The column of dates or timestamps that puts the rows in time order. It becomes the
            series&rsquo; time index, so no step may use it. Automatic picks the only column that
            looks like dates. With no date column the rows are taken to be in time order already;
            with several you must pick one. Missing or repeated dates stop training with an
            explanation.
          </InfoTooltip>
          <Select
            id={dateId}
            className="w-44"
            value={f.date_column ?? ''}
            disabled={disabled}
            onChange={(v) => {
              const base = { fh: f.fh, fold: f.fold, fold_strategy: f.fold_strategy };
              onChange(v ? { ...base, date_column: v } : base);
            }}
            options={[
              { value: '', label: 'Automatic' },
              ...dateCandidates.map((c) => ({ value: c, label: `${c} (looks like dates)` })),
              ...others.map((c) => ({ value: c, label: c })),
            ]}
          />
        </div>
        <div className="flex items-center gap-1.5">
          <label htmlFor={fhId} className="font-medium text-ink-700 dark:text-ink-200">
            Forecast horizon
          </label>
          <InfoTooltip label="About the forecast horizon">
            How many future periods each forecast covers (for monthly data, 12 means one year
            ahead). Range {FH_RANGE.min} to {FH_RANGE.max}. The last {f.fh} periods are held out
            to score the models, and each cross-validation fold forecasts {f.fh} periods too, so
            a longer horizon needs a longer series and is usually harder to forecast well.
          </InfoTooltip>
          <IntBox
            id={fhId}
            value={f.fh}
            low={FH_RANGE.min}
            high={FH_RANGE.max}
            disabled={disabled}
            onCommit={(n) => onChange({ ...f, fh: n })}
          />
          <span className="text-ink-500">periods</span>
        </div>
        <div className="flex items-center gap-1.5">
          <label htmlFor={foldId} className="font-medium text-ink-700 dark:text-ink-200">
            CV folds
          </label>
          <InfoTooltip label="About cross-validation folds">
            How many times each model is trained on the past and scored on the next {f.fh}{' '}
            periods. Range {FORECAST_FOLDS_RANGE.min} to {FORECAST_FOLDS_RANGE.max}. More folds
            give a steadier score but take longer and need more history.
          </InfoTooltip>
          <IntBox
            id={foldId}
            value={f.fold}
            low={FORECAST_FOLDS_RANGE.min}
            high={FORECAST_FOLDS_RANGE.max}
            disabled={disabled}
            onCommit={(n) => onChange({ ...f, fold: n })}
          />
        </div>
        <div className="flex items-center gap-1.5">
          <span className="font-medium text-ink-700 dark:text-ink-200">Fold strategy</span>
          <InfoTooltip label="About the fold strategy">
            Expanding: every fold trains on all history up to its cutoff, so later folds see more
            data. Sliding: every fold trains on a window of the same length that moves forward,
            which suits series whose behaviour drifts over time.
          </InfoTooltip>
          <SegmentedControl<FoldStrategy>
            aria-label="Fold strategy"
            className="!p-0.5 !text-xs font-medium"
            value={f.fold_strategy}
            onChange={(s) => onChange({ ...f, fold_strategy: s })}
            options={[
              { value: 'expanding', label: 'Expanding', disabled },
              { value: 'sliding', label: 'Sliding', disabled },
            ]}
          />
        </div>
      </div>
      {auto && dateCandidates.length === 0 && (
        <p className="mt-2 text-[12px] text-ink-600 dark:text-ink-300" data-testid="no-date-notice">
          {NO_DATE_NOTICE}
        </p>
      )}
      {auto && dateCandidates.length > 1 && (
        <p className="mt-2 text-[12px] text-danger-600 dark:text-danger-500" role="alert">
          Several columns look like dates ({dateCandidates.join(', ')}). Pick the date column
          that orders the series.
        </p>
      )}
      <p
        className={`mt-2 text-[12px] ${tooShort ? 'text-danger-600 dark:text-danger-500' : 'text-ink-500'}`}
        role={tooShort ? 'alert' : undefined}
      >
        {tooShort
          ? `These settings need at least ${needed} rows; this dataset has ${rows}. Lower the horizon or the number of folds.`
          : `These settings need at least ${needed} rows of history.`}
      </p>
    </Card>
  );
}
