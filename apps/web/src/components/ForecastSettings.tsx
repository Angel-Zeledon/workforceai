/**
 * Forecast settings of a time-series pipeline (Algorithms step): forecast
 * horizon, number of cross-validation folds and how the folds' training
 * window moves. Each field explains itself in a "?" tooltip.
 */

import { CalendarRange } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type {
  CalendarCountry,
  FoldStrategy,
  ForecastSettings as ForecastSettingsValue,
} from '@/api/types';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import {
  CALENDAR_COUNTRIES,
  FH_RANGE,
  FORECAST_FOLDS_RANGE,
  NO_DATE_NOTICE_KEY,
  defaultGapFill,
  minRowsForForecast,
  resolveForecast,
} from './ForecastSettings.helpers';
import { WithHelp } from '@/components/ui/HelpTip';

const inputCls =
  'w-20 rounded-lg border border-ink-200 bg-white px-2 py-1 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

function clampInt(text: string, low: number, high: number, fallback: number): number {
  const n = Math.round(Number(text));
  if (text.trim() === '' || !Number.isFinite(n)) return fallback;
  return Math.min(high, Math.max(low, n));
}

/** Integer box that lets the user type freely and clamps on blur. */
export function IntBox({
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
  /** The series being forecast: its name suggests the gap rule. */
  target?: string | null;
  disabled?: boolean;
}

export function ForecastSettings({
  value,
  onChange,
  rows,
  dateColumns = [],
  dateCandidates = [],
  target = null,
  disabled,
}: ForecastSettingsProps) {
  const { t } = useTranslation('experiments');
  const fhId = useId();
  const foldId = useId();
  const dateId = useId();
  const seriesId = useId();
  const gapId = useId();
  const calendarId = useId();
  const f = resolveForecast(value);
  const calendar = f.calendar;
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
          <WithHelp id="studio.forecastSettings">{t('forecast.title')}</WithHelp>
        </>
      }
    >
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-[13px]">
        <div className="flex items-center gap-1.5">
          <label htmlFor={dateId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('forecast.dateColumn')}
          </label>
          <InfoTooltip label={t('forecast.dateColumnAboutAria')}>{t('forecast.dateColumnAbout')}</InfoTooltip>
          <Select
            id={dateId}
            className="w-44"
            value={f.date_column ?? ''}
            disabled={disabled}
            onChange={(v) => {
              const base = {
                fh: f.fh,
                fold: f.fold,
                fold_strategy: f.fold_strategy,
                ...(f.gap_fill ? { gap_fill: f.gap_fill } : {}),
                ...(f.calendar ? { calendar: f.calendar } : {}),
                ...(f.series_column && f.series_column !== v ? { series_column: f.series_column } : {}),
              };
              onChange(v ? { ...base, date_column: v } : base);
            }}
            options={[
              { value: '', label: t('forecast.automatic') },
              ...dateCandidates.map((c) => ({ value: c, label: t('forecast.looksLikeDates', { column: c }) })),
              ...others.map((c) => ({ value: c, label: c })),
            ]}
          />
        </div>
        <div className="flex items-center gap-1.5">
          <label htmlFor={fhId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('forecast.horizon')}
          </label>
          <InfoTooltip label={t('forecast.horizonAboutAria')}>
            {t('forecast.horizonAbout', {
              min: formatInteger(FH_RANGE.min),
              max: formatInteger(FH_RANGE.max),
              fh: formatInteger(f.fh),
            })}
          </InfoTooltip>
          <IntBox
            id={fhId}
            value={f.fh}
            low={FH_RANGE.min}
            high={FH_RANGE.max}
            disabled={disabled}
            onCommit={(n) => onChange({ ...f, fh: n })}
          />
          <span className="text-ink-500 dark:text-ink-400">{t('forecast.periods')}</span>
        </div>
        <div className="flex items-center gap-1.5">
          <label htmlFor={foldId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('forecast.folds')}
          </label>
          <InfoTooltip label={t('forecast.foldsAboutAria')}>
            {t('forecast.foldsAbout', {
              fh: formatInteger(f.fh),
              min: formatInteger(FORECAST_FOLDS_RANGE.min),
              max: formatInteger(FORECAST_FOLDS_RANGE.max),
            })}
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
          <span className="font-medium text-ink-700 dark:text-ink-200">{t('forecast.foldStrategy')}</span>
          <InfoTooltip label={t('forecast.foldStrategyAboutAria')}>{t('forecast.foldStrategyAbout')}</InfoTooltip>
          <SegmentedControl<FoldStrategy>
            aria-label={t('forecast.foldStrategy')}
            className="!p-0.5 !text-xs font-medium"
            value={f.fold_strategy}
            onChange={(s) => onChange({ ...f, fold_strategy: s })}
            options={[
              { value: 'expanding', label: t('forecast.expanding'), disabled },
              { value: 'sliding', label: t('forecast.sliding'), disabled },
            ]}
          />
        </div>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-3 border-t border-ink-100 pt-3 text-[13px] dark:border-ink-800">
        <div className="flex items-center gap-1.5">
          <label htmlFor={seriesId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('forecast.seriesColumn')}
          </label>
          <InfoTooltip label={t('forecast.seriesColumnAboutAria')}>{t('forecast.seriesColumnAbout')}</InfoTooltip>
          <Select
            id={seriesId}
            className="w-44"
            value={f.series_column ?? ''}
            disabled={disabled}
            onChange={(v) => {
              const next: ForecastSettingsValue = { ...f };
              if (v) next.series_column = v;
              else delete next.series_column;
              onChange(next);
            }}
            options={[
              { value: '', label: t('forecast.singleSeries') },
              ...dateColumns.filter((c) => c !== f.date_column).map((c) => ({ value: c, label: c })),
            ]}
          />
        </div>
        <div className="flex items-center gap-1.5">
          <label htmlFor={gapId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('forecast.gapFill')}
          </label>
          <InfoTooltip label={t('forecast.gapFillAboutAria')}>{t('forecast.gapFillAbout')}</InfoTooltip>
          <Select
            id={gapId}
            className="w-52"
            value={f.gap_fill ?? ''}
            disabled={disabled}
            onChange={(v) => {
              const next: ForecastSettingsValue = { ...f };
              if (v === 'zero' || v === 'interpolate') next.gap_fill = v;
              else delete next.gap_fill;
              onChange(next);
            }}
            options={[
              {
                value: '',
                label: t('forecast.gapFillAuto', { rule: t(`forecast.gapFillRules.${defaultGapFill(target)}`) }),
              },
              { value: 'zero', label: t('forecast.gapFillRules.zero') },
              { value: 'interpolate', label: t('forecast.gapFillRules.interpolate') },
            ]}
          />
        </div>
        <div className="flex items-center gap-1.5">
          <label htmlFor={calendarId} className="font-medium text-ink-700 dark:text-ink-200">
            {t('forecast.calendar')}
          </label>
          <InfoTooltip label={t('forecast.calendarAboutAria')}>{t('forecast.calendarAbout')}</InfoTooltip>
          <Select
            id={calendarId}
            className="w-40"
            value={f.calendar?.country ?? ''}
            disabled={disabled}
            onChange={(v) => {
              const next: ForecastSettingsValue = { ...f };
              if (v) next.calendar = { country: v as CalendarCountry, events: f.calendar?.events ?? true };
              else delete next.calendar;
              onChange(next);
            }}
            options={[
              { value: '', label: t('forecast.calendarOff') },
              ...CALENDAR_COUNTRIES.map((c) => ({ value: c, label: t(`forecast.countries.${c}`) })),
            ]}
          />
          {calendar && (
            <span className="ml-2 inline-flex items-center gap-1.5">
              <Checkbox
                checked={calendar.events !== false}
                disabled={disabled}
                aria-label={t('forecast.retailEvents')}
                onChange={(on) => onChange({ ...f, calendar: { ...calendar, events: on } })}
              />
              <span className="text-ink-600 dark:text-ink-300">{t('forecast.retailEvents')}</span>
            </span>
          )}
        </div>
      </div>
      {auto && dateCandidates.length === 0 && (
        <p className="mt-2 text-[12px] text-ink-600 dark:text-ink-300" data-testid="no-date-notice">
          {t(NO_DATE_NOTICE_KEY)}
        </p>
      )}
      {auto && dateCandidates.length > 1 && (
        <p className="mt-2 text-[12px] text-danger-600 dark:text-danger-500" role="alert">
          {t('forecast.severalDates', { columns: dateCandidates.join(', ') })}
        </p>
      )}
      <p
        className={`mt-2 text-[12px] ${tooShort ? 'text-danger-600 dark:text-danger-500' : 'text-ink-500'}`}
        role={tooShort ? 'alert' : undefined}
      >
        {tooShort
          ? t('forecast.tooShort', { needed: formatInteger(needed), rows: formatInteger(rows) })
          : t('forecast.minRows', { needed: formatInteger(needed) })}
      </p>
    </Card>
  );
}
