/**
 * Modal that runs the deployment-risk-review LLM consultation on a
 * specific Pipeline before the user deploys it.
 *
 * Contract: fires once on open (auto-mutation), renders the standard
 * `LLMAdvice` envelope with the verdict prominently displayed. The UI
 * does NOT block the Deploy button; the reviewer is advisory per SPEC
 * § 12.3. Built on the shared `<Dialog>` (name, Escape, focus handling).
 */

import { useEffect } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { formatInteger } from '@/i18n/format';
import { CodeBox } from '@/components/ui/CodeBox';
import { Dialog } from '@/components/Dialog';

export interface DeploymentReviewModalProps {
  pipelineId: string;
  pipelineName: string;
  open: boolean;
  onClose: () => void;
}

/** Classify the verdict string the LLM returned, for tone-coded rendering. */
function verdictTone(suggestedAction: string): string {
  const v = suggestedAction.toUpperCase();
  if (v.startsWith('DO NOT DEPLOY')) return 'text-danger-700 dark:text-danger-400';
  if (v.startsWith('APPROVE WITH CAVEATS')) return 'text-warn-700 dark:text-warn-400';
  if (v.startsWith('APPROVE')) return 'text-success-700 dark:text-success-400';
  return 'text-ink-900 dark:text-ink-100';
}

const SECTION_HEADING = 'text-xs uppercase tracking-wider text-ink-500 dark:text-ink-400 mb-1';

export function DeploymentReviewModal({
  pipelineId,
  pipelineName,
  open,
  onClose,
}: DeploymentReviewModalProps) {
  const { t } = useTranslation('deploy');
  const review = useMutation({
    mutationFn: () => llmApi.reviewDeployment({ pipeline_id: pipelineId }),
  });

  useEffect(() => {
    if (open && !review.isPending && !review.data && !review.error) {
      review.mutate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) review.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const advice = review.data?.response_json;
  const tone = advice?.suggested_action ? verdictTone(advice.suggested_action) : '';

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={t('review.title')}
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
          i18nKey="review.reviewing"
          components={{ code: <code className="font-mono text-ink-900 dark:text-ink-100">{pipelineName}</code> }}
        />
      </p>

      {review.isPending && (
        <p className="hint" role="status">
          {t('review.pending')}
        </p>
      )}
      {review.error && (
        <p className="error" role="alert">
          {errorMessage(review.error)}
        </p>
      )}

      {advice && (
        <div className="space-y-5">
          {advice.suggested_action && (
            <section>
              <h3 className={SECTION_HEADING}>{t('review.verdict')}</h3>
              <p className={`text-lg font-medium ${tone}`}>{advice.suggested_action}</p>
            </section>
          )}

          {advice.reasoning_summary && (
            <section>
              <h3 className={SECTION_HEADING}>{t('review.review')}</h3>
              <p className="text-sm text-ink-600 dark:text-ink-300 whitespace-pre-wrap">
                {advice.reasoning_summary}
              </p>
            </section>
          )}

          {advice.risk_flags.length > 0 && (
            <section>
              <h3 className={SECTION_HEADING}>{t('review.risks')}</h3>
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
              <h3 className={SECTION_HEADING}>{t('review.hints')}</h3>
              <CodeBox raw>{JSON.stringify(advice.suggested_config_json, null, 2)}</CodeBox>
            </section>
          )}

          {review.data && (
            <p className="hint pt-3 border-t border-ink-200 dark:border-ink-800">
              {t('review.meta', {
                provider: review.data.provider,
                model: review.data.model_name,
                latency: formatInteger(review.data.latency_ms),
              })}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}
