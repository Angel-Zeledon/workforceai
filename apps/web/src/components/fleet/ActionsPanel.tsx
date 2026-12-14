/** Batch actions of the workspace: what waits for a decision, and what ran. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage, localizeCode } from '@/api/errors';
import { fleetApi, type FleetAction } from '@/api/fleet';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { HINT, actionTone } from './fleetUi';

export function ActionsPanel({ wsId }: { wsId: string }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['fleet-actions', wsId] as const;
  const list = useQuery({
    queryKey: key,
    queryFn: () => fleetApi.actions(wsId),
    enabled: !!wsId,
    refetchInterval: (q) => (q.state.status === 'error' ? false : 20_000),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: key });
    void qc.invalidateQueries({ queryKey: ['fleet', wsId] });
  };
  const decide = useMutation({
    mutationFn: (v: { id: string; verb: 'approve' | 'reject' | 'cancel' }) =>
      v.verb === 'approve' ? fleetApi.approve(v.id) : v.verb === 'reject' ? fleetApi.reject(v.id) : fleetApi.cancel(v.id),
    onSuccess: refresh,
  });
  const [open, setOpen] = useState<string | null>(null);
  const items = list.data?.items ?? [];

  return (
    <section className="space-y-2" aria-label={t('fleet.batches.title')}>
      <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        <WithHelp id="deploy.fleetBatch">{t('fleet.batches.title')}</WithHelp>
      </h3>
      {list.isLoading && <p className={HINT}>{t('states.loading', { ns: 'common' })}</p>}
      {list.error && <p className="error">{errorMessage(list.error)}</p>}
      {list.data && items.length === 0 && <p className={HINT}>{t('fleet.batches.empty')}</p>}
      <ul className="space-y-2">
        {items.map((a) => (
          <li key={a.id} className="card space-y-1.5">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="font-medium text-ink-900 dark:text-ink-50">
                {t(`fleet.actions.${a.action}`)} · {t('fleet.batches.targets', { count: a.targets.length })}
              </span>
              <StatusChip tone={actionTone[a.state]}>{t(`fleet.batches.state.${a.state}`)}</StatusChip>
              <span className={HINT}>
                {a.requested_by?.name ?? '-'}
                {a.requested_at ? ` · ${formatDateTime(a.requested_at)}` : ''}
              </span>
              <Button variant="ghost" onClick={() => setOpen(open === a.id ? null : a.id)} aria-expanded={open === a.id}>
                {t('fleet.batches.details')}
              </Button>
            </div>
            {a.reason && <p className={HINT}>{a.reason}</p>}
            {a.state === 'pending_approval' && (
              <div className="flex flex-wrap gap-2">
                {a.can_decide && (
                  <>
                    <Button variant="primary" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, verb: 'approve' })}>
                      {t('fleet.batches.approve')}
                    </Button>
                    <Button disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, verb: 'reject' })}>
                      {t('fleet.batches.reject')}
                    </Button>
                  </>
                )}
                {!a.can_decide && <span className={HINT}>{t('fleet.batches.waiting')}</span>}
                <Button variant="ghost" disabled={decide.isPending} onClick={() => decide.mutate({ id: a.id, verb: 'cancel' })}>
                  {t('fleet.batches.cancel')}
                </Button>
              </div>
            )}
            {open === a.id && <BatchDetail action={a} />}
          </li>
        ))}
      </ul>
      {decide.error && (
        <p role="alert" className="error">
          {errorMessage(decide.error)}
        </p>
      )}
    </section>
  );
}

function BatchDetail({ action: a }: { action: FleetAction }) {
  const { t } = useTranslation('deploy');
  const lines = a.results ?? a.plan.map((p) => ({ ...p, ok: null as boolean | null, code: p.skip, detail: p.will }));
  return (
    <ul className="divide-y divide-[#f1f1f3] rounded-lg border border-[#ececef] text-[13px] dark:divide-ink-800 dark:border-ink-800">
      {lines.map((l) => (
        <li key={`${l.kind}:${l.id}`} className="flex flex-wrap gap-x-3 px-3 py-1.5">
          <span className="font-medium">{l.label}</span>
          <span className="text-ink-600 dark:text-ink-300">
            {a.results == null
              ? (l.detail ?? '')
              : l.ok === true
                ? t('fleet.batches.ok', { detail: l.detail ?? '' })
                : l.ok === false
                  ? t('fleet.batches.failed', { reason: localizeCode(l.code, null, l.detail) ?? '' })
                  : t('fleet.batches.skipped', { reason: localizeCode(l.code, null, l.code) ?? '' })}
          </span>
        </li>
      ))}
      {a.decision_note && <li className="px-3 py-1.5 text-ink-500">{a.decision_note}</li>}
    </ul>
  );
}
