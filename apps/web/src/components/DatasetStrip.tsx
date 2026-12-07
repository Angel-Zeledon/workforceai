/** One line on top of the columns: which data, how big, what is predicted. */

import { Blend, CalendarDays, Database, Target } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { DatasetProfile } from '@/api/endpoints';
import { formatInteger, formatPercent } from '@/i18n/format';
import { InfoTooltip } from '@/components/ui/InfoTooltip';

export interface DatasetStripProps {
  profile: DatasetProfile | undefined;
  loading: boolean;
  target: string | null;
  isForecast: boolean;
  dateColumn: string | null;
  /** Opens the Data step. */
  onOpenData: (() => void) | null;
  /** Names of the datasets this one was prepared from (Prepare data), when it is a derived dataset. */
  builtFrom?: string[];
}

export function DatasetStrip({
  profile,
  loading,
  target,
  isForecast,
  dateColumn,
  onOpenData,
  builtFrom,
}: DatasetStripProps) {
  const { t } = useTranslation('studio');
  return (
    <div
      data-testid="dataset-strip"
      className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-[12px] border border-[#ececef] bg-white px-3.5 py-2.5 text-[13px] text-ink-600 dark:border-ink-800 dark:bg-ink-900 dark:text-ink-300"
    >
      <span className="flex min-w-0 items-center gap-2">
        <Database size={15} aria-hidden className="shrink-0 text-ink-500 dark:text-ink-400" />
        {loading ? (
          <span role="status">{t('datasetStrip.loading')}</span>
        ) : profile ? (
          <>
            <span className="min-w-0 truncate font-semibold text-ink-900 dark:text-ink-50">
              {profile.name ?? t('datasetStrip.unnamed')}
            </span>
            <span className="whitespace-nowrap">
              {t('canvas.rows', {
                count: profile.shape.rows,
                formatted: formatInteger(profile.shape.rows),
              })}
              {' · '}
              {t('canvas.cols', {
                count: profile.shape.cols,
                formatted: formatInteger(profile.shape.cols),
              })}
            </span>
          </>
        ) : (
          <span>{t('datasetStrip.none')}</span>
        )}
      </span>
      {builtFrom && builtFrom.length > 0 && (
        <span className="flex min-w-0 items-center gap-1.5" data-testid="dataset-built-from">
          <Blend size={15} aria-hidden className="shrink-0 text-ink-500 dark:text-ink-400" />
          <span className="truncate">{t('datasetStrip.builtFrom', { names: builtFrom.join(', ') })}</span>
        </span>
      )}
      {profile && profile.missing_pct > 0 && (
        <span className="text-warn-700 dark:text-warn-400">
          {t('datasetStrip.missing', { pct: formatPercent(profile.missing_pct, 1) })}
        </span>
      )}
      {target && (
        <span className="flex items-center gap-1.5">
          <Target size={15} aria-hidden className="shrink-0 text-ink-500 dark:text-ink-400" />
          {isForecast ? t('datasetStrip.forecasts') : t('datasetStrip.predicts')}{' '}
          <span className="font-mono font-semibold text-ink-900 dark:text-ink-50">{target}</span>
          <InfoTooltip label={t('datasetStrip.targetAria')}>
            {t('datasetStrip.targetHint')}
          </InfoTooltip>
        </span>
      )}
      {isForecast && dateColumn && (
        <span className="flex items-center gap-1.5">
          <CalendarDays size={15} aria-hidden className="shrink-0 text-ink-500 dark:text-ink-400" />
          {t('datasetStrip.dateIndex')}{' '}
          <span className="font-mono font-semibold text-ink-900 dark:text-ink-50">{dateColumn}</span>
        </span>
      )}
      {onOpenData && (
        <button
          type="button"
          onClick={onOpenData}
          className="font-medium text-accent-700 underline-offset-2 hover:underline dark:text-accent-300 sm:ml-auto"
        >
          {t('datasetStrip.profileLink')}
        </button>
      )}
    </div>
  );
}
