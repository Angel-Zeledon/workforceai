/** Plan, confirm and request one action (roll back, scale, pause, resume) on the selected endpoints. */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage, localizeCode } from '@/api/errors';
import { fleetApi, type FleetActionBody, type FleetActionKind, type FleetRow, type FleetTarget } from '@/api/fleet';
import { Dialog } from '@/components/Dialog';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { Button } from '@/components/ui/Button';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { HINT, NUM_INPUT, INPUT, numOrNull } from './fleetUi';

export interface BatchActionDialogProps {
  wsId: string;
  action: FleetActionKind;
  rows: FleetRow[];
  onClose: () => void;
  onDone: () => void;
}

export function BatchActionDialog({ wsId, action, rows, onClose, onDone }: BatchActionDialogProps) {
  const { t } = useTranslation('deploy');
  const [lo, setLo] = useState('');
  const [hi, setHi] = useState('');
  const [exact, setExact] = useState('');
  const [reason, setReason] = useState('');

  const targets: FleetTarget[] = rows.map((r) => ({ kind: 'deployment', id: r.id, label: r.slug }));
  const params: NonNullable<FleetActionBody['params']> = {};
  if (action === 'scale') {
    const a = numOrNull(lo);
    const b = numOrNull(hi);
    const c = numOrNull(exact);
    if (a != null) params.min_replicas = a;
    if (b != null) params.max_replicas = b;
    if (c != null) params.replicas = c;
  }
  const scaleValid = action !== 'scale' || Object.keys(params).length > 0;
  const body: FleetActionBody = { action, targets, params, reason: reason.trim() || undefined };

  const plan = useQuery({
    queryKey: ['fleet-plan', wsId, action, targets.map((x) => x.id), params],
    queryFn: () => fleetApi.plan(wsId, body),
    enabled: scaleValid,
    retry: false,
  });
  const send = useMutation({ mutationFn: () => fleetApi.request(wsId, body), onSuccess: onDone });

  const runnable = plan.data?.runnable ?? 0;
  const approval = plan.data?.needs_approval ?? true;

  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={t(`fleet.dialog.title.${action}`, { count: rows.length })}
      description={t(`fleet.dialog.about.${action}`)}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t('fleet.dialog.cancel')}
          </Button>
          <Button
            variant="primary"
            disabled={!scaleValid || runnable === 0 || send.isPending || !plan.data}
            onClick={() => send.mutate()}
          >
            {approval ? t('fleet.dialog.requestApproval') : t('fleet.dialog.run')}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        {action === 'scale' && (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <HelpLabel htmlFor="fleet-scale-min" help="deploy.fleetScale">
              {t('fleet.dialog.minReplicas')}
            </HelpLabel>
            <HelpLabel htmlFor="fleet-scale-max" help="deploy.fleetScale">
              {t('fleet.dialog.maxReplicas')}
            </HelpLabel>
            <HelpLabel htmlFor="fleet-scale-now" help="deploy.fleetScaleNow">
              {t('fleet.dialog.replicasNow')}
            </HelpLabel>
            <input id="fleet-scale-min" type="number" min={0} className={NUM_INPUT} value={lo} onChange={(e) => setLo(e.target.value)} />
            <input id="fleet-scale-max" type="number" min={1} className={NUM_INPUT} value={hi} onChange={(e) => setHi(e.target.value)} />
            <input id="fleet-scale-now" type="number" min={0} className={NUM_INPUT} value={exact} onChange={(e) => setExact(e.target.value)} />
          </div>
        )}

        <section aria-label={t('fleet.dialog.plan')}>
          <h3 className="mb-1.5 text-[12.5px] font-semibold text-ink-700 dark:text-ink-200">{t('fleet.dialog.plan')}</h3>
          {plan.isLoading && <p className={HINT}>{t('states.loading', { ns: 'common' })}</p>}
          {plan.data && (
            <ul className="divide-y divide-[#f1f1f3] rounded-lg border border-[#ececef] dark:divide-ink-800 dark:border-ink-800">
              {plan.data.plan.map((p) => (
                <li key={`${p.kind}:${p.id}`} className="flex flex-wrap items-center gap-x-3 px-3 py-1.5 text-[13px]">
                  <span className="font-medium text-ink-900 dark:text-ink-50">{p.label}</span>
                  <span className={p.skip ? 'text-ink-500' : 'text-ink-700 dark:text-ink-200'}>
                    {p.skip ? (localizeCode(p.skip, null, p.skip) ?? p.skip) : (p.will ?? '')}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {plan.data && (
            <p className={`${HINT} mt-1.5`}>
              {approval ? t('fleet.dialog.needsApproval') : t('fleet.dialog.runsNow')}
            </p>
          )}
        </section>

        <div>
          <HelpLabel htmlFor="fleet-reason" help="deploy.fleetReason">
            {t('fleet.dialog.reason')}
          </HelpLabel>
          <textarea
            id="fleet-reason"
            className={INPUT}
            rows={2}
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </div>
        {plan.error && !send.error && (
          <p role="alert" className="error">
            {errorMessage(plan.error)}
          </p>
        )}
        {send.error && <PlanLimitNotice error={send.error} workspaceId={wsId} />}
      </div>
    </Dialog>
  );
}
