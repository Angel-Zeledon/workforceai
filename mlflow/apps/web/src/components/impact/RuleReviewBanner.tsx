/**
 * Shown on every tab of a deployment while its action rule needs review: the model
 * changed and the cut-off could not be recalculated, so predictions carry no yes/no
 * until someone saves a decision for the new model (or turns the rule off).
 */
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { AlertTriangle } from 'lucide-react';
import { decisionApi } from '@/api/decision';
import { errorMessage } from '@/api/errors';
import type { Deployment } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { formatDate } from '@/i18n/format';

export function RuleReviewBanner({ deployment, canWrite }: { deployment: Deployment; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const off = useMutation({
    mutationFn: () => decisionApi.setDeployment(deployment.id, false),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['deployments'] }),
  });
  const rule = deployment.decision_rule;
  if (!rule?.needs_review) return null;
  const impact =
    deployment.run_id && deployment.trial_id
      ? `/runs/${encodeURIComponent(deployment.run_id)}/trials/${encodeURIComponent(deployment.trial_id)}?tab=impact`
      : null;
  return (
    <div
      role="alert"
      className="flex flex-col gap-2 rounded-xl border border-warn-500/40 bg-warn-50 px-4 py-3 text-[13px] text-warn-700 dark:bg-warn-500/15 dark:text-warn-500 sm:flex-row sm:items-center"
    >
      <AlertTriangle className="hidden h-5 w-5 shrink-0 sm:block" aria-hidden />
      <div className="min-w-0 flex-1">
        <p className="font-semibold">{t('detail.decision.reviewTitle')}</p>
        <p>
          {t('detail.decision.needsReview', {
            date: rule.recalibrated_at ? formatDate(rule.recalibrated_at) : '',
          })}
        </p>
        {off.isError ? <p className="mt-1">{errorMessage(off.error)}</p> : null}
      </div>
      {canWrite && (
        <div className="flex shrink-0 flex-wrap gap-2">
          {impact && (
            <Link
              to={impact}
              className="inline-flex items-center rounded-lg bg-warn-700 px-3 py-1.5 text-[13px] font-medium text-white hover:bg-warn-800 dark:bg-warn-500 dark:text-ink-950"
            >
              {t('detail.decision.reviewOpen')}
            </Link>
          )}
          <Button variant="secondary" disabled={off.isPending} onClick={() => off.mutate()}>
            {t('detail.decision.reviewOff')}
          </Button>
        </div>
      )}
    </div>
  );
}
