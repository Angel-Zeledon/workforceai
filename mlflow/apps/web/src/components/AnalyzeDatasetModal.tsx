/**
 * Modal dialog that drives the dataset-consultant LLM call.
 *
 * Opens with the given `dataSourceId` + `workspaceId` and waits for an
 * explicit "Analyze" click (each consultation is a paid provider call, so it
 * never fires on open). Then calls `llmApi.analyzeDataset` and renders the
 * returned `LLMAdvice` envelope:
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
import { HelpTip } from '@/components/ui/HelpTip';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { useEffect } from 'react';
import { RiskFlagPills } from '@/components/RiskFlagPills';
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
    // Reset when closed so re-opening starts from the explicit "Analyze" step.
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
        <>
          <button type="button" onClick={onClose} className="btn-secondary">
            {t('actions.close', { ns: 'common' })}
          </button>
          {!analyze.data && (
            <button
              type="button"
              className="btn-primary"
              disabled={analyze.isPending}
              onClick={() => analyze.mutate()}
            >
              {analyze.isPending
                ? t('analyze.analyzingButton')
                : analyze.error
                  ? t('actions.retry', { ns: 'common' })
                  : t('analyze.start')}
            </button>
          )}
        </>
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

      {!analyze.isPending && !analyze.data && !analyze.error && (
        <p className="hint">
          {t('analyze.intro')} <HelpTip id="data.aiConsultant" className="align-text-bottom" />
        </p>
      )}
      {analyze.isPending && (
        <p className="hint" role="status">
          {t('analyze.pending')}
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
              <RiskFlagPills flags={advice.risk_flags} />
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
