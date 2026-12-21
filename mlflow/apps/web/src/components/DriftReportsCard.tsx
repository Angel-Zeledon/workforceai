/**
 * Surfaces drift reports for a given Deployment: lists existing snapshots,
 * lets an admin record a new one by pasting feature-drift + prediction-drift
 * JSON, and opens `<DriftAnalysisModal>` for any row.
 *
 * v1 design note: we don't compute drift server-side yet (no prediction log
 * + no job queue). The UI lets the caller paste JSON so CI tools + notebooks
 * can POST reports programmatically and still have a place to see them in
 * the app.
 */

import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { driftApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import type { DriftReportRead } from '@/api/types';
import { formatDate, formatFixed, formatInteger } from '@/i18n/format';
import { ArrowRight, Sparkles } from 'lucide-react';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { StatusChip } from '@/components/deploy/StatusChip';
import { DriftAnalysisModal } from './DriftAnalysisModal';
import { DRIFT_STATUS_LABEL, DRIFT_STATUS_TONE } from './driftStatus';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

export interface DriftReportsCardProps {
  deploymentId: string;
  /** False for read-only workspace roles: "Record report" is hidden. */
  canWrite?: boolean;
}

/** Default textarea content — guides the user to the JSON shape the server expects. */
const FEATURE_DRIFT_PLACEHOLDER = JSON.stringify(
  { amount: { score: 0.31, kind: 'psi' }, age: { score: 0.05, kind: 'ks' } },
  null,
  2,
);
const PREDICTION_DRIFT_PLACEHOLDER = JSON.stringify(
  { kind: 'js', score: 0.02 },
  null,
  2,
);

export function DriftReportsCard({ deploymentId, canWrite = true }: DriftReportsCardProps) {
  const { t } = useTranslation('monitoring');
  const qc = useQueryClient();
  const reports = useQuery({
    queryKey: ['drift-reports', deploymentId],
    queryFn: () => driftApi.list(deploymentId),
    enabled: !!deploymentId,
  });

  // ─────────────── form state
  const [score, setScore] = useState('0.2');
  const [sampleSize, setSampleSize] = useState('');
  const [featureJson, setFeatureJson] = useState(FEATURE_DRIFT_PLACEHOLDER);
  const [predictionJson, setPredictionJson] = useState(PREDICTION_DRIFT_PLACEHOLDER);
  const [formError, setFormError] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);

  const create = useMutation({
    mutationFn: () => {
      setFormError(null);
      const numericScore = Number(score);
      if (!Number.isFinite(numericScore) || numericScore < 0 || numericScore > 1) {
        throw new Error(t('reports.scoreError'));
      }
      let featureParsed: Record<string, unknown>;
      try {
        featureParsed = JSON.parse(featureJson) as Record<string, unknown>;
      } catch {
        throw new Error(t('reports.featureJsonError'));
      }
      let predictionParsed: Record<string, unknown> | null = null;
      if (predictionJson.trim()) {
        try {
          predictionParsed = JSON.parse(predictionJson) as Record<string, unknown>;
        } catch {
          throw new Error(t('reports.predictionJsonError'));
        }
      }
      const now = new Date();
      const weekAgo = new Date(now.getTime() - 7 * 24 * 60 * 60 * 1000);
      return driftApi.create(deploymentId, {
        window_start: weekAgo.toISOString(),
        window_end: now.toISOString(),
        drift_score: numericScore,
        // The Pydantic validator on the server enforces shape; we only
        // sanity-check the parse here.
        feature_drift_json: featureParsed as Record<
          string,
          { score: number; kind: 'psi' | 'ks' | 'chi2' | 'missing_rate' }
        >,
        prediction_drift_json: predictionParsed as
          | { kind: 'js' | 'ks'; score: number }
          | null,
        sample_size: sampleSize.trim() ? Number(sampleSize) : null,
      });
    },
    onSuccess: () => {
      setFormOpen(false);
      qc.invalidateQueries({ queryKey: ['drift-reports', deploymentId] });
    },
    onError: (err: Error) => setFormError(errorMessage(err)),
  });

  const [pageRaw, setPage] = useState(0);
  const total = reports.data?.length ?? 0;
  const page = clampPage(pageRaw, total);
  useEffect(() => {
    if (page !== pageRaw) setPage(page);
  }, [page, pageRaw]);

  // ─────────────── modal state
  const [analyzing, setAnalyzing] = useState<DriftReportRead | null>(null);

  return (
    <section>
      <header className="mb-3 flex items-baseline justify-between">
        <h2 className="text-sm font-medium text-ink-900 dark:text-ink-100">{t('reports.title')}</h2>
        <div className="flex items-center gap-3">
          <span className="hint">{t('reports.total', { n: formatInteger(reports.data?.length ?? 0) })}</span>
          {canWrite && (
            <button
              className="btn-secondary text-xs"
              onClick={() => setFormOpen((v) => !v)}
            >
              {formOpen ? t('actions.cancel', { ns: 'common' }) : t('reports.record')}
            </button>
          )}
        </div>
      </header>

      {canWrite && formOpen && (
        <div className="card mb-4 space-y-3">
          <p className="hint">
            <Trans
              t={t}
              i18nKey="reports.intro"
              components={{ status: <code />, score: <code /> }}
            />
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
            className="grid gap-3 md:grid-cols-2"
          >
            <div>
              <div className="mb-1 flex items-center gap-1">
<label className="field" htmlFor="drift-score">{t('reports.scoreLabel')}</label>
<HelpTip id="deploy.driftScore" />
</div>
              <input
                id="drift-score"
                className="input"
                value={score}
                onChange={(e) => setScore(e.target.value)}
                inputMode="decimal"
                placeholder="0.2"
              />
            </div>
            <div>
              <div className="mb-1 flex items-center gap-1">
<label className="field" htmlFor="drift-sample">{t('reports.sampleLabel')}</label>
<HelpTip id="deploy.sampleSize" />
</div>
              <input
                id="drift-sample"
                className="input"
                value={sampleSize}
                onChange={(e) => setSampleSize(e.target.value)}
                inputMode="numeric"
                placeholder={t('reports.samplePlaceholder')}
              />
            </div>
            <div className="md:col-span-2">
              <div className="mb-1 flex items-center gap-1">
<label className="field" htmlFor="drift-feature-json">{t('reports.featureJsonLabel')}</label>
<HelpTip id="deploy.featureDrift" />
</div>
              <textarea
                id="drift-feature-json"
                rows={5}
                className="input font-mono text-xs resize-y"
                value={featureJson}
                onChange={(e) => setFeatureJson(e.target.value)}
              />
            </div>
            <div className="md:col-span-2">
              <label className="field" htmlFor="drift-prediction-json">
                {t('reports.predictionJsonLabel')}
              </label>
              <textarea
                id="drift-prediction-json"
                rows={3}
                className="input font-mono text-xs resize-y"
                value={predictionJson}
                onChange={(e) => setPredictionJson(e.target.value)}
              />
            </div>
            {formError && (
              <p className="error md:col-span-2">{formError}</p>
            )}
            {create.error && !formError && (
              <ErrorBanner error={create.error} />
            )}
            <div className="md:col-span-2 flex justify-end gap-2">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setFormOpen(false)}
              >
                {t('actions.cancel', { ns: 'common' })}
              </button>
              <button
                type="submit"
                className="btn-primary"
                disabled={create.isPending}
              >
                {create.isPending ? t('reports.recording') : t('reports.submit')}
              </button>
            </div>
          </form>
        </div>
      )}

      {reports.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {reports.error && <ErrorBanner error={reports.error} />}

      {reports.data && reports.data.length === 0 && (
        <div className="card text-sm text-ink-500">
          <Trans
            t={t}
            i18nKey="reports.empty"
            components={{
              route: (
                <code className="font-mono text-xs">
                  /api/v1/deployments/{deploymentId}/drift-reports
                </code>
              ),
            }}
          />
        </div>
      )}

      {reports.data && reports.data.length > 0 && (
        <div className="card p-0 overflow-hidden">
          <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-white text-ink-500 dark:bg-ink-900 dark:text-ink-400">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('reports.colWindow')}</th>
                <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.driftScore">{t('reports.colScore')}</WithHelp></th>
                <th className="px-4 py-2 text-left font-medium">{t('fields.status', { ns: 'common' })}</th>
                <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.sampleSize">{t('reports.colSample')}</WithHelp></th>
                <th className="px-4 py-2 text-right font-medium">{t('reports.colAction')}</th>
              </tr>
            </thead>
            <tbody>
              {paginate(reports.data, page).map((r) => (
                <tr
                  key={r.id}
                  className="border-t border-ink-200 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-950/40"
                >
                  <td className="px-4 py-2 text-xs text-ink-500 dark:text-ink-400 font-mono whitespace-nowrap">
                    <span className="sr-only">
                      {t('reports.windowRangeAria', {
                        from: formatDate(r.window_start, 'date'),
                        to: formatDate(r.window_end, 'date'),
                      })}
                    </span>
                    <span aria-hidden className="inline-flex items-center gap-1">
                      {formatDate(r.window_start, 'date')}
                      <ArrowRight className="h-3 w-3 shrink-0" />
                      {formatDate(r.window_end, 'date')}
                    </span>
                  </td>
                  <td className="px-4 py-2 font-mono tabular-nums">
                    {formatFixed(r.drift_score, 3)}
                  </td>
                  <td className="px-4 py-2">
                    <StatusChip tone={DRIFT_STATUS_TONE[r.drift_status] ?? 'neutral'}>
                      {DRIFT_STATUS_LABEL[r.drift_status]
                        ? t(DRIFT_STATUS_LABEL[r.drift_status]!)
                        : r.drift_status}
                    </StatusChip>
                  </td>
                  <td className="px-4 py-2 font-mono text-xs tabular-nums">
                    {r.sample_size ?? '—'}
                  </td>
                  <td className="px-4 py-2 text-right">
                    <button
                      type="button"
                      className="btn-ghost text-xs inline-flex items-center gap-1"
                      onClick={() => setAnalyzing(r)}
                    >
                      <Sparkles className="h-3.5 w-3.5 shrink-0" aria-hidden />
                      {t('reports.analyze')}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}
      {reports.data && reports.data.length > 0 && (
        <Pagination page={page} total={total} onPage={setPage} className="mt-3" />
      )}

      {analyzing && (
        <DriftAnalysisModal
          report={analyzing}
          open={!!analyzing}
          onClose={() => setAnalyzing(null)}
        />
      )}
    </section>
  );
}
