/**
 * Modal that drives the experiment-designer LLM consultation.
 *
 * Inputs:
 *  - a dataset picker (workspace's CSV uploads — mandatory, since the LLM
 *    reads the column profile)
 *  - a free-text goal ("predict churn", "baseline regression on prices")
 *
 * Output: renders the standard `LLMAdvice` envelope + the suggested
 * `RunConfig`-shaped JSON. No one-click apply in v1 (waits on the canonical
 * `RunConfig` Pydantic model, MVP-1 exit criterion).
 */

import { useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { dataSourcesApi, llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { formatInteger } from '@/i18n/format';

export interface ExperimentDesignerModalProps {
  workspaceId: string;
  open: boolean;
  onClose: () => void;
}

export function ExperimentDesignerModal({
  workspaceId,
  open,
  onClose,
}: ExperimentDesignerModalProps) {
  const { t } = useTranslation('experiments');
  // Only CSV uploads can be analysed — the consultation needs a column profile.
  const sources = useQuery({
    queryKey: ['data-sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId),
    enabled: open && !!workspaceId,
  });
  const csvs = useMemo(
    () => (sources.data ?? []).filter((d) => d.kind === 'csv_upload'),
    [sources.data],
  );

  const [dataSourceId, setDataSourceId] = useState('');
  const [goal, setGoal] = useState('');

  const design = useMutation({
    mutationFn: () =>
      llmApi.designExperiment({
        workspace_id: workspaceId,
        data_source_id: dataSourceId,
        goal: goal.trim(),
      }),
  });

  if (!open) return null;

  const advice = design.data?.response_json;
  const canSubmit =
    dataSourceId.length > 0 && goal.trim().length > 0 && !design.isPending;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-white/80 px-4"
      role="dialog"
      aria-modal="true"
      onClick={onClose}
    >
      <div
        className="relative card max-w-2xl w-full max-h-[85vh] overflow-auto"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-start justify-between gap-4 mb-4">
          <div>
            <h2 className="text-sm font-medium text-ink-900">{t('designer.title')}</h2>
            <p className="hint mt-1">
              {t('designer.intro')}
            </p>
          </div>
          <button
            onClick={onClose}
            className="btn-ghost text-xs"
            aria-label={t('actions.close', { ns: 'common' })}
          >
            ✕
          </button>
        </header>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canSubmit) design.mutate();
          }}
          className="space-y-4"
        >
          <div>
            <label className="field" htmlFor="ds">
              {t('designer.datasetLabel')} <span className="text-danger-500">*</span>
            </label>
            <select
              id="ds"
              className="input"
              value={dataSourceId}
              onChange={(e) => setDataSourceId(e.target.value)}
              required
            >
              <option value="">{t('designer.datasetPlaceholder')}</option>
              {csvs.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            {csvs.length === 0 && sources.isFetched && (
              <p className="hint mt-1">
                {t('designer.noCsvs')}
              </p>
            )}
          </div>

          <div>
            <label className="field" htmlFor="goal">
              {t('designer.goalLabel')} <span className="text-danger-500">*</span>
            </label>
            <textarea
              id="goal"
              rows={3}
              className="input"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder={t('designer.goalPlaceholder')}
              required
            />
          </div>

          {design.error && <p className="error">{errorMessage(design.error)}</p>}

          <button type="submit" className="btn-primary w-full" disabled={!canSubmit}>
            {design.isPending ? t('designer.submitting') : t('designer.submit')}
          </button>
        </form>

        {advice && (
          <section className="mt-6 space-y-5 border-t border-ink-200 pt-6">
            {advice.suggested_action && (
              <div>
                <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('designer.suggestedAction')}
                </h3>
                <p className="text-ink-900">{advice.suggested_action}</p>
              </div>
            )}

            {advice.reasoning_summary && (
              <div>
                <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('designer.reasoning')}
                </h3>
                <p className="text-sm text-ink-600 whitespace-pre-wrap">
                  {advice.reasoning_summary}
                </p>
              </div>
            )}

            {advice.risk_flags.length > 0 && (
              <div>
                <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('designer.riskFlags')}
                </h3>
                <div className="flex flex-wrap gap-1">
                  {advice.risk_flags.map((r) => (
                    <span
                      key={r}
                      className="kbd text-warn-500 border-warn-500/50"
                    >
                      {r}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                {t('designer.suggestedConfig')}
              </h3>
              <pre data-i18n-ignore className="bg-white border border-ink-200 rounded p-3 font-mono text-xs text-ink-900 overflow-x-auto">
                {JSON.stringify(advice.suggested_config_json, null, 2)}
              </pre>
              <p className="hint mt-2">
                <Trans
                  t={t}
                  i18nKey="designer.advisoryNote"
                  components={{ code: <code className="font-mono" /> }}
                />
              </p>
            </div>

            {design.data && (
              <p className="hint">
                {t('designer.meta', {
                  provider: design.data.provider,
                  model: design.data.model_name,
                  latency: formatInteger(design.data.latency_ms),
                })}
              </p>
            )}
          </section>
        )}

        <footer className="mt-6 flex justify-end">
          <button onClick={onClose} className="btn-secondary">
            {t('actions.close', { ns: 'common' })}
          </button>
        </footer>
      </div>
    </div>
  );
}
