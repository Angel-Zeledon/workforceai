/**
 * Modal that runs the drift-analysis LLM consultation on a specific
 * DriftReport. Same structural pattern as `<DeploymentReviewModal>` —
 * auto-fires on open, renders the canonical `LLMAdvice` envelope,
 * tone-codes the verdict. Built on the shared `<Dialog>` (name, Escape,
 * focus handling) instead of a bespoke overlay.
 */

import { useEffect } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { DriftReportRead } from '@/api/types';
import { formatDate, formatFixed, formatInteger } from '@/i18n/format';
import { DRIFT_STATUS_LABEL } from './driftStatus';
import { CodeBox } from '@/components/ui/CodeBox';
import { Dialog } from '@/components/Dialog';

export interface DriftAnalysisModalProps {
  report: DriftReportRead;
  open: boolean;
  onClose: () => void;
}

/** Map the 4 verdict prefixes the analyst prompt promises. */
function verdictTone(suggestedAction: string): string {
  const v = suggestedAction.toUpperCase();
  if (v.startsWith('RETRAIN NOW')) return 'text-danger-700 dark:text-danger-400';
  if (v.startsWith('INVESTIGATE')) return 'text-warn-700 dark:text-warn-400';
  if (v.startsWith('MONITOR')) return 'text-ink-700 dark:text-ink-200';
  if (v.startsWith('NO ACTION')) return 'text-success-700 dark:text-success-400';
  return 'text-ink-900 dark:text-ink-100';
}

const SECTION_HEADING = 'text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1';

export function DriftAnalysisModal({ report, open, onClose }: DriftAnalysisModalProps) {
  const { t } = useTranslation('monitoring');
  const analyze = useMutation({
    mutationFn: () => llmApi.analyzeDrift({ drift_report_id: report.id }),
  });

  useEffect(() => {
    if (open && !analyze.isPending && !analyze.data && !analyze.error) {
      analyze.mutate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) analyze.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const advice = analyze.data?.response_json;
  const tone = advice?.suggested_action ? verdictTone(advice.suggested_action) : '';

  // Sort features by drift score descending — helps the user spot the
  // dominant drivers without reading every row.
  const sortedFeatures = Object.entries(report.feature_drift_json ?? {}).sort(
    ([, a], [, b]) => (b?.score ?? 0) - (a?.score ?? 0),
  );

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('analysis.title')}
      size="lg"
      footer={
        <button type="button" onClick={onClose} className="btn-secondary">
          {t('actions.close', { ns: 'common' })}
        </button>
      }
    >
      <p className="hint mb-4">
        <Trans
          t={t}
          i18nKey="analysis.window"
          values={{
            score: formatFixed(report.drift_score, 3),
            status: DRIFT_STATUS_LABEL[report.drift_status]
              ? t(DRIFT_STATUS_LABEL[report.drift_status]!)
              : report.drift_status,
          }}
          components={{
            from: <span className="font-mono text-ink-900 dark:text-ink-100">{formatDate(report.window_start, 'date')}</span>,
            to: <span className="font-mono text-ink-900 dark:text-ink-100">{formatDate(report.window_end, 'date')}</span>,
          }}
        />
      </p>

      {/* ─────────────── the snapshot the analyst is reading from */}
      <section className="mb-5">
        <h3 className={SECTION_HEADING}>{t('analysis.snapshot')}</h3>
        {sortedFeatures.length === 0 ? (
          <p className="hint">{t('analysis.noBreakdown')}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-ink-500 dark:text-ink-400">
                <tr>
                  <th className="text-left font-medium py-1">{t('analysis.colFeature')}</th>
                  <th className="text-left font-medium py-1">{t('analysis.colKind')}</th>
                  <th className="text-right font-medium py-1">{t('analysis.colScore')}</th>
                </tr>
              </thead>
              <tbody>
                {sortedFeatures.map(([name, entry]) => (
                  <tr key={name} className="border-t border-ink-200 dark:border-ink-800">
                    <td className="py-1 font-mono text-ink-900 dark:text-ink-100">{name}</td>
                    <td className="py-1 font-mono text-ink-500 dark:text-ink-400">{entry.kind}</td>
                    <td className="py-1 text-right font-mono text-ink-900 dark:text-ink-100">
                      {entry.kind === 'insufficient_data' ? (
                        t('analysis.notScored')
                      ) : entry.kind === 'not_monitored' ? (
                        <span title={t('analysis.notMonitoredHint')}>
                          {t('analysis.notMonitored')}
                        </span>
                      ) : (
                        formatFixed(entry.score, 3)
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* ─────────────── LLM output */}
      {analyze.isPending && (
        <p className="hint" role="status">
          {t('analysis.pending')}
        </p>
      )}
      {analyze.error && (
        <p className="error" role="alert">
          {errorMessage(analyze.error)}
        </p>
      )}

      {advice && (
        <div className="space-y-5">
          {advice.suggested_action && (
            <section>
              <h3 className={SECTION_HEADING}>{t('analysis.verdict')}</h3>
              <p className={`text-lg font-medium ${tone}`}>{advice.suggested_action}</p>
            </section>
          )}

          {advice.reasoning_summary && (
            <section>
              <h3 className={SECTION_HEADING}>{t('analysis.reasoning')}</h3>
              <p className="text-sm text-ink-600 dark:text-ink-300 whitespace-pre-wrap">
                {advice.reasoning_summary}
              </p>
            </section>
          )}

          {advice.risk_flags.length > 0 && (
            <section>
              <h3 className={SECTION_HEADING}>{t('analysis.risks')}</h3>
              <ul className="flex flex-wrap gap-1">
                {advice.risk_flags.map((r) => (
                  <li key={r} className="kbd text-warn-700 border-warn-500/50 dark:text-warn-400">
                    {r}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {Object.keys(advice.suggested_config_json).length > 0 && (
            <section>
              <h3 className={SECTION_HEADING}>{t('analysis.hints')}</h3>
              <CodeBox raw>{JSON.stringify(advice.suggested_config_json, null, 2)}</CodeBox>
            </section>
          )}

          {analyze.data && (
            <p className="hint pt-3 border-t border-ink-200 dark:border-ink-800">
              {t('analysis.meta', {
                provider: analyze.data.provider,
                model: analyze.data.model_name,
                latency: formatInteger(analyze.data.latency_ms),
              })}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}
