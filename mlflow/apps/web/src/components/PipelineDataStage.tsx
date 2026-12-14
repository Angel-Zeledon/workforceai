/**
 * Data step of a pipeline: the dataset it uses, what it predicts, what may be
 * wrong with it and some rows. Another dataset means another pipeline (a copy
 * of this one), because the transformations belong to these columns.
 */
import { useState, type ReactNode } from 'react';
import { ArrowUpRight, CircleAlert, Info, Replace, Target } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { DatasetProfile } from '@/api/endpoints';
import type { PipelineSpecRead } from '@/api/types';
import { warningText } from '@/components/dataQuality.helpers';
import { DataQualityPanel } from '@/components/DataQualityPanel';
import { DuplicateDialog } from '@/components/PipelineManagement';
import { StageHeading } from '@/components/StageHeading';
import { Button } from '@/components/ui/Button';
import { EMPTY_VALUE, formatInteger, formatPercent } from '@/i18n/format';

const SHOWN_WARNINGS = 5;
const SHOWN_ROWS = 6;

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[12px] text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="truncate text-[15px] font-semibold tabular-nums text-ink-900 dark:text-ink-50">{value}</dd>
    </div>
  );
}

export interface PipelineDataStageProps {
  spec: PipelineSpecRead;
  wsId: string;
  projectId: string;
  profile: DatasetProfile | undefined;
  loading: boolean;
  error: string | null;
  target: string | null;
  isForecast: boolean;
  /** The full exploration page of this dataset (leaves the pipeline). */
  exploreHref: string | null;
  readOnly: boolean;
  /** Edits on screen that are not in the saved version. */
  unsaved: boolean;
  /** Opens the copy that uses the other dataset. */
  onCopied: (copy: PipelineSpecRead) => void;
  /** The data doctor panel. */
  doctor?: ReactNode;
}

export function PipelineDataStage({
  spec,
  wsId,
  projectId,
  profile,
  loading,
  error,
  target,
  isForecast,
  exploreHref,
  readOnly,
  unsaved,
  onCopied,
  doctor,
}: PipelineDataStageProps) {
  const { t } = useTranslation('studio');
  const { t: td } = useTranslation('data');
  const [changing, setChanging] = useState(false);
  const [allWarnings, setAllWarnings] = useState(false);
  const warnings = profile?.warnings ?? [];
  const shown = allWarnings ? warnings : warnings.slice(0, SHOWN_WARNINGS);
  const rows = (profile?.sample ?? []).slice(0, SHOWN_ROWS);
  const columns = profile?.columns.map((c) => c.name) ?? [];
  const card = 'rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900';

  return (
    <section aria-labelledby="data-stage-title">
      <StageHeading id="data-stage-title" title={t('dataStage.title')} lead={t('dataStage.lead')}>
        {!readOnly && profile && (
          <Button icon={Replace} onClick={() => setChanging(true)}>
            {t('dataStage.change')}
          </Button>
        )}
      </StageHeading>

      {loading && (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('datasetStrip.loading')}
        </p>
      )}
      {error && <p className="error">{error}</p>}
      {!loading && !profile && !error && (
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('datasetStrip.none')}</p>
      )}

      {profile && (
        <div className="space-y-4">
          <div className={`${card} p-4`}>
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
              <p className="min-w-0 truncate text-[15px] font-semibold text-ink-900 dark:text-ink-50">
                {profile.name ?? t('datasetStrip.unnamed')}
              </p>
              {exploreHref && (
                <Link
                  to={exploreHref}
                  className="inline-flex items-center gap-1 text-[13px] font-medium text-accent-700 underline-offset-2 hover:underline dark:text-accent-300"
                >
                  {t('dataStage.explore')}
                  <ArrowUpRight size={14} aria-hidden />
                </Link>
              )}
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
              <Fact label={t('dataStage.rows')} value={formatInteger(profile.shape.rows)} />
              <Fact label={t('dataStage.columns')} value={formatInteger(profile.shape.cols)} />
              <Fact label={t('dataStage.empty')} value={formatPercent(profile.missing_pct, 1)} />
              <Fact label={t('dataStage.duplicates')} value={formatInteger(profile.duplicates)} />
            </dl>
            <p className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-[#f1f1f3] pt-3 text-[13px] text-ink-600 dark:border-ink-800 dark:text-ink-300">
              <Target size={15} aria-hidden className="shrink-0 text-ink-500 dark:text-ink-400" />
              {target ? (
                <>
                  {isForecast ? t('datasetStrip.forecasts') : t('datasetStrip.predicts')}{' '}
                  <span className="font-mono font-semibold text-ink-900 dark:text-ink-50">{target}</span>
                </>
              ) : (
                t('dataStage.noTarget')
              )}
            </p>
          </div>

          {doctor}

          <div className={card}>
            <h3 className="px-4 pt-3 text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">
              {t('dataStage.warnings', { count: warnings.length })}
            </h3>
            {warnings.length === 0 ? (
              <p className="px-4 pb-3 pt-1 text-[13px] text-ink-600 dark:text-ink-300">{t('dataStage.noWarnings')}</p>
            ) : (
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
                {shown.map((w, i) => {
                  const Icon = w.severity === 'info' ? Info : CircleAlert;
                  return (
                    <li key={`${w.kind}:${w.column ?? ''}:${i}`} className="flex items-start gap-2.5 px-4 py-2.5 text-[13px]">
                      <Icon
                        size={15}
                        aria-hidden
                        className={`mt-0.5 shrink-0 ${
                          w.severity === 'error'
                            ? 'text-danger-600'
                            : w.severity === 'warn'
                              ? 'text-warn-600'
                              : 'text-ink-500'
                        }`}
                      />
                      <span className="min-w-0 break-words text-ink-800 dark:text-ink-100">
                        {w.column && <span className="font-mono font-semibold">{w.column}: </span>}
                        {warningText(w, td)}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
            {warnings.length > SHOWN_WARNINGS && (
              <button
                type="button"
                aria-expanded={allWarnings}
                onClick={() => setAllWarnings((v) => !v)}
                className="w-full border-t border-[#f1f1f3] px-4 py-2 text-left text-[13px] font-medium text-accent-700 hover:bg-ink-50 dark:border-ink-800 dark:text-accent-300 dark:hover:bg-ink-800/60"
              >
                {allWarnings ? t('dataStage.fewer') : t('dataStage.allWarnings', { n: formatInteger(warnings.length) })}
              </button>
            )}
          </div>

          {rows.length > 0 && (
            <div className={`${card} overflow-hidden`}>
              <h3 className="px-4 pb-2 pt-3 text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">
                {t('dataStage.sample', { count: rows.length })}
              </h3>
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={t('dataStage.sample', { count: rows.length })}>
                <table className="w-full text-[12.5px]">
                  <thead>
                    <tr className="border-y border-[#f1f1f3] text-ink-500 dark:border-ink-800 dark:text-ink-400">
                      {columns.map((c) => (
                        <th
                          key={c}
                          scope="col"
                          className={`whitespace-nowrap px-3.5 py-1.5 text-left font-medium ${
                            c === target ? 'text-accent-700 dark:text-accent-300' : ''
                          }`}
                        >
                          {c}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row, i) => (
                      <tr key={i} className="border-b border-[#f1f1f3] last:border-0 dark:border-ink-800">
                        {columns.map((c) => (
                          <td key={c} className="max-w-[220px] truncate whitespace-nowrap px-3.5 py-1.5 font-mono tabular-nums">
                            {row[c] === null || row[c] === undefined || row[c] === '' ? (
                              <span className="text-ink-400">{EMPTY_VALUE}</span>
                            ) : (
                              String(row[c])
                            )}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {profile.quality && (
            <details className={`${card} px-4 py-3`}>
              <summary className="cursor-pointer select-none text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">
                {t('dataStage.quality', { score: formatInteger(profile.quality.score) })}
              </summary>
              <div className="mt-3">
                <DataQualityPanel profile={profile} />
              </div>
            </details>
          )}
        </div>
      )}

      <DuplicateDialog
        spec={changing ? spec : null}
        wsId={wsId}
        projectId={projectId}
        onClose={() => setChanging(false)}
        otherDataset
        unsaved={unsaved}
        onCreated={onCopied}
      />
    </section>
  );
}
