/**
 * Modal dialog that drives the dataset-consultant LLM call.
 *
 * Opens with the given `dataSourceId` + `workspaceId`, fires
 * `llmApi.analyzeDataset`, renders the returned `LLMAdvice` envelope:
 *   - suggested_action as a headline
 *   - reasoning_summary below
 *   - risk_flags as chips
 *   - suggested_config_json as a pretty-printed JSON block
 *
 * The LLM is advisory. The modal deliberately does *not* offer a
 * "Apply these settings" button — that's a V2 feature once the
 * RunConfig Pydantic model (ROADMAP MVP-1 exit) is live. For now
 * users copy + paste the suggested values into the setup wizard.
 */

import { useMutation } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useEffect } from 'react';
import { formatInteger } from '@/i18n/format';

export interface AnalyzeDatasetModalProps {
  workspaceId: string;
  dataSourceId: string;
  dataSourceName: string;
  taskTypeHint?: string | null;
  open: boolean;
  onClose: () => void;
}

export function AnalyzeDatasetModal({
  workspaceId,
  dataSourceId,
  dataSourceName,
  taskTypeHint,
  open,
  onClose,
}: AnalyzeDatasetModalProps) {
  const { t } = useTranslation('data');
  const analyze = useMutation({
    mutationFn: () =>
      llmApi.analyzeDataset({
        workspace_id: workspaceId,
        data_source_id: dataSourceId,
        task_type_hint: taskTypeHint ?? null,
      }),
  });

  useEffect(() => {
    if (open && !analyze.isPending && !analyze.data && !analyze.error) {
      analyze.mutate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    // Reset when closed so re-opening re-fires.
    if (!open) analyze.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const advice = analyze.data?.response_json;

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
            <h2 className="text-sm font-medium text-ink-900">{t('analyze.title')}</h2>
            <p className="hint mt-1">
              <Trans
                t={t}
                i18nKey="analyze.analyzing"
                values={{ name: dataSourceName }}
                components={{ code: <code className="font-mono text-ink-900" data-i18n-ignore /> }}
              />
            </p>
          </div>
          <button onClick={onClose} className="btn-ghost text-xs" aria-label={t('actions.close', { ns: 'common' })}>
            ✕
          </button>
        </header>

        {analyze.isPending && (
          <p className="hint">{t('analyze.pending')}</p>
        )}
        {analyze.error && <p className="error">{errorMessage(analyze.error)}</p>}

        {advice && (
          <div className="space-y-5">
            {advice.suggested_action && (
              <section>
                <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('analyze.suggestedAction')}
                </h3>
                <p className="text-ink-900" data-i18n-ignore>{advice.suggested_action}</p>
              </section>
            )}

            {advice.reasoning_summary && (
              <section>
                <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('analyze.reasoning')}
                </h3>
                <p className="text-sm text-ink-600 whitespace-pre-wrap" data-i18n-ignore>
                  {advice.reasoning_summary}
                </p>
              </section>
            )}

            {advice.risk_flags.length > 0 && (
              <section>
                <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                  {t('analyze.riskFlags')}
                </h3>
                <div className="flex flex-wrap gap-1" data-i18n-ignore>
                  {advice.risk_flags.map((r) => (
                    <span
                      key={r}
                      className="kbd text-warn-500 border-warn-500/50"
                    >
                      {r}
                    </span>
                  ))}
                </div>
              </section>
            )}

            <section>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 mb-1">
                {t('analyze.suggestedConfig')}
              </h3>
              <pre
                className="bg-white border border-ink-200 rounded p-3 font-mono text-xs text-ink-900 overflow-x-auto"
                data-i18n-ignore
              >
                {JSON.stringify(advice.suggested_config_json, null, 2)}
              </pre>
              <p className="hint mt-2">
                {t('analyze.advisory')}
              </p>
            </section>

            {analyze.data && (
              <p className="hint pt-3 border-t border-ink-200">
                {t('analyze.footer', {
                  provider: analyze.data.provider,
                  model: analyze.data.model_name,
                  ms: formatInteger(analyze.data.latency_ms),
                })}
              </p>
            )}
          </div>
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
