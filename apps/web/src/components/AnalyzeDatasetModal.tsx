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
import { CodeBox } from '@/components/ui/CodeBox';
import { Dialog } from '@/components/Dialog';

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

  const advice = analyze.data?.response_json;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('analyze.title')}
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
          i18nKey="analyze.analyzing"
          values={{ name: dataSourceName }}
          components={{ code: <code className="font-mono text-ink-900 dark:text-ink-100" data-i18n-ignore /> }}
        />
      </p>

      {analyze.isPending && (
        <p className="hint">{t('analyze.pending')}</p>
      )}
      {analyze.error && <p className="error">{errorMessage(analyze.error)}</p>}

      {advice && (
        <div className="space-y-5">
          {advice.suggested_action && (
            <section>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('analyze.suggestedAction')}
              </h3>
              <p className="text-ink-900 dark:text-ink-100" data-i18n-ignore>{advice.suggested_action}</p>
            </section>
          )}

          {advice.reasoning_summary && (
            <section>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('analyze.reasoning')}
              </h3>
              <p className="text-sm text-ink-600 dark:text-ink-300 whitespace-pre-wrap" data-i18n-ignore>
                {advice.reasoning_summary}
              </p>
            </section>
          )}

          {advice.risk_flags.length > 0 && (
            <section>
              <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
                {t('analyze.riskFlags')}
              </h3>
              <div className="flex flex-wrap gap-1" data-i18n-ignore>
                {advice.risk_flags.map((r) => (
                  <span
                    key={r}
                    className="kbd text-warn-700 dark:text-warn-400 border-warn-500/50"
                  >
                    {r}
                  </span>
                ))}
              </div>
            </section>
          )}

          <section>
            <h3 className="text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1">
              {t('analyze.suggestedConfig')}
            </h3>
            <CodeBox raw>
              {JSON.stringify(advice.suggested_config_json, null, 2)}
            </CodeBox>
            <p className="hint mt-2">
              {t('analyze.advisory')}
            </p>
          </section>

          {analyze.data && (
            <p className="hint pt-3 border-t border-ink-200 dark:border-ink-800">
              {t('analyze.footer', {
                provider: analyze.data.provider,
                model: analyze.data.model_name,
                ms: formatInteger(analyze.data.latency_ms),
              })}
            </p>
          )}
        </div>
      )}

    </Dialog>
  );
}
