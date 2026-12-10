/** Apply reweighing or a per-group threshold optimizer to a model and compare fairness before and after. */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { modelBreadthApi, type MitigationResult } from '@/api/modelBreadth';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';

function gap(r: MitigationResult['before']): string {
  const v = r.disparity?.selection_rate;
  return v == null ? '-' : `${(v * 100).toFixed(1)}%`;
}

export function MitigationPanel({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const [column, setColumn] = useState('');
  const [method, setMethod] = useState<'reweighing' | 'threshold_optimizer'>('reweighing');
  const [criterion, setCriterion] = useState<'demographic_parity' | 'equal_opportunity'>('demographic_parity');
  const history = useQuery({ queryKey: ['mitigations', runId, trialId], queryFn: () => modelBreadthApi.mitigations(runId, trialId) });
  const apply = useMutation({
    mutationFn: () =>
      modelBreadthApi.mitigate(runId, trialId, {
        method,
        column,
        save_model: true,
        ...(method === 'threshold_optimizer' ? { criterion } : {}),
      }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['mitigations', runId, trialId] }),
  });
  const shown = apply.data ?? history.data?.items?.[0];

  return (
    <Card>
      <h3 className="flex items-center gap-1 font-medium">{t('breadth.mitigation.title')} <HelpTip id="runs.mitigation" /></h3>
      <form
        className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]"
        onSubmit={(e) => {
          e.preventDefault();
          apply.mutate();
        }}
      >
        <input className="input" aria-label={t('breadth.mitigation.column')} placeholder={t('breadth.mitigation.column')} value={column} onChange={(e) => setColumn(e.target.value)} />
        <select className="input" aria-label={t('breadth.mitigation.method')} value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
          <option value="reweighing">{t('breadth.mitigation.reweighing')}</option>
          <option value="threshold_optimizer">{t('breadth.mitigation.threshold')}</option>
        </select>
        {method === 'threshold_optimizer' ? (
          <select className="input" aria-label={t('breadth.mitigation.criterion')} value={criterion} onChange={(e) => setCriterion(e.target.value as typeof criterion)}>
            <option value="demographic_parity">{t('breadth.mitigation.parity')}</option>
            <option value="equal_opportunity">{t('breadth.mitigation.opportunity')}</option>
          </select>
        ) : (
          <span />
        )}
        <Button type="submit" disabled={!column || apply.isPending}>{t('breadth.mitigation.apply')}</Button>
      </form>
      {apply.error ? <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">{errorMessage(apply.error)}</p> : null}
      {shown ? (
        <div className="mt-3 space-y-1 text-sm">
          <p>{t('breadth.mitigation.gap')}: {t('breadth.mitigation.before')} <strong>{gap(shown.before)}</strong>, {t('breadth.mitigation.after')} <strong>{gap(shown.after)}</strong></p>
          {shown.new_trial_id ? <p>{t('breadth.mitigation.newModel', { id: shown.new_trial_id })}</p> : null}
          {(shown.warnings ?? []).map((w) => (
            <p key={w} className="text-warn-700 dark:text-warn-400">{t(`breadth.mitigation.warn.${w}`, { defaultValue: w })}</p>
          ))}
        </div>
      ) : null}
    </Card>
  );
}
