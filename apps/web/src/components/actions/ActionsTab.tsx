/**
 * The "Actions" tab of a deployment: rules ("when this happens, tell that
 * destination"), the destinations of the workspace and the delivery log with retry.
 * Viewers read; editors manage rules; admins manage destinations.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { BellRing, CircleAlert, Pencil, Plus, RotateCw, Send, Trash2 } from 'lucide-react';
import { actionsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import type { ActionDelivery, ActionDestination, ActionRule } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime } from '@/i18n/format';
import { deliveryTone, dyn } from './actions.helpers';
import { ActionRuleWizard } from './ActionRuleWizard';
import { DestinationForm } from './DestinationForm';

export interface ActionsTabProps {
  deploymentId: string;
  workspaceId: string;
  canWrite: boolean;
  isAdmin: boolean;
}

export function ActionsTab({ deploymentId, workspaceId, canWrite, isAdmin }: ActionsTabProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [wizard, setWizard] = useState<{ open: boolean; rule: ActionRule | null }>({ open: false, rule: null });
  const [removing, setRemoving] = useState<ActionRule | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const rules = useQuery({
    queryKey: ['actions', 'rules', deploymentId],
    queryFn: () => actionsApi.rules(deploymentId),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['actions'] });
  };
  const toggle = useMutation({
    mutationFn: (r: ActionRule) => actionsApi.patchRule(r.id, { enabled: !r.enabled }),
    onSuccess: refresh,
    onError: (e) => setNotice(errorMessage(e)),
  });
  const test = useMutation({
    mutationFn: (r: ActionRule) => actionsApi.testRule(r.id),
    onSuccess: (d) => {
      setNotice(
        d.status === 'sent'
          ? t('actions.testSent')
          : (localizeCode(d.error_code, d.error_params, null) ?? t('actions.testFailed')),
      );
      refresh();
    },
    onError: (e) => setNotice(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (r: ActionRule) => actionsApi.removeRule(r.id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });

  return (
    <div className="space-y-4">
      <Card
        header={
          <>
            <BellRing className="h-4 w-4" />
            <span>{t('actions.title')}</span>
            <HelpTip id="deploy.actionRule" />
            {canWrite && (
              <Button variant="primary" icon={Plus} className="ml-auto" onClick={() => setWizard({ open: true, rule: null })}>
                {t('actions.new')}
              </Button>
            )}
          </>
        }
      >
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('actions.intro')}</p>
        {!canWrite && <p className="mt-2 text-[12px] text-ink-500">{t('actions.readOnly')}</p>}
        {notice && (
          <p role="status" className="mt-2 text-[12px] text-ink-600 dark:text-ink-300">
            {notice}
          </p>
        )}
      </Card>

      {rules.isError && (
        <RetryErrorCard error={rules.error} title={t('actions.loadError')} onRetry={() => void rules.refetch()} />
      )}
      {rules.data && rules.data.length === 0 && (
        <Card>
          <p className="text-[14px] font-medium">{t('actions.empty')}</p>
          <p className="mt-1 text-[13px] text-ink-500">{t('actions.emptyHint')}</p>
        </Card>
      )}
      {(rules.data ?? []).map((r) => (
        <Card
          key={r.id}
          header={
            <>
              <span className="min-w-0 truncate">{r.name}</span>
              {!r.enabled && <StatusChip tone="neutral">{t('actions.off')}</StatusChip>}
              {r.last_status && (
                <StatusChip tone={r.last_status === 'sent' ? 'success' : 'danger'}>
                  {dyn(t, `actions.status.${r.last_status}`, { defaultValue: r.last_status })}
                </StatusChip>
              )}
            </>
          }
        >
          <div className="space-y-2">
            <p className="text-[13px] text-ink-700 dark:text-ink-200">{ruleSentence(t, r)}</p>
            <p className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-500">
              <span>{r.destination ? `${r.destination.name} (${dyn(t, `actions.kind.${r.destination.kind}`)})` : t('actions.noDestination')}</span>
              <span>{r.last_fired_at ? t('actions.lastSent', { when: formatDateTime(r.last_fired_at) }) : t('actions.neverSent')}</span>
            </p>
            {canWrite && (
              <div className="flex flex-wrap items-center gap-2">
                <Button icon={Send} disabled={test.isPending} onClick={() => test.mutate(r)}>
                  {t('actions.sendTest')}
                </Button>
                <Button icon={Pencil} onClick={() => setWizard({ open: true, rule: r })}>
                  {t('actions.edit')}
                </Button>
                <Button variant="ghost" icon={Trash2} onClick={() => setRemoving(r)}>
                  {t('actions.delete')}
                </Button>
                <span className="ml-auto flex items-center gap-2 text-[12px] text-ink-500">
                  {r.enabled ? t('actions.on') : t('actions.off')}
                  <Switch checked={r.enabled} aria-label={t('actions.toggle', { name: r.name })} disabled={toggle.isPending} onChange={() => toggle.mutate(r)} />
                </span>
              </div>
            )}
          </div>
        </Card>
      ))}

      <DestinationsCard workspaceId={workspaceId} isAdmin={isAdmin} />
      <DeliveryLog deploymentId={deploymentId} canWrite={canWrite} />

      <ActionRuleWizard
        open={wizard.open}
        onClose={() => {
          setWizard({ open: false, rule: null });
          refresh();
        }}
        workspaceId={workspaceId}
        deploymentId={deploymentId}
        isAdmin={isAdmin}
        rule={wizard.rule}
      />
      <ConfirmDialog
        open={!!removing}
        title={t('actions.deleteTitle')}
        body={t('actions.deleteBody')}
        confirmLabel={t('actions.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </div>
  );
}

function ruleSentence(t: (k: string, o?: Record<string, unknown>) => string, r: ActionRule): string {
  const c = r.condition;
  if (r.trigger === 'prediction.completed') {
    return c.column
      ? t('actions.sentence.predictionColumn', { rows: c.min_rows ?? 1, cond: r.condition_text })
      : t('actions.sentence.predictionRows', { rows: c.min_rows ?? 1 });
  }
  if (r.trigger === 'drift.alert') {
    return c.min_psi !== undefined ? t('actions.sentence.driftPsi', { psi: c.min_psi }) : t('actions.sentence.drift');
  }
  if (r.trigger === 'retrain.finished') {
    return c.outcomes?.length
      ? t('actions.sentence.retrainSome', { outcomes: c.outcomes.map((o) => dyn(t, `actions.outcome.${o}`)).join(', ') })
      : t('actions.sentence.retrain');
  }
  return t('actions.sentence.error');
}

function DestinationsCard({ workspaceId, isAdmin }: { workspaceId: string; isAdmin: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<ActionDestination | null>(null);
  const [result, setResult] = useState<{ id: string; text: string; ok: boolean } | null>(null);
  const list = useQuery({
    queryKey: ['actions', 'destinations', workspaceId],
    queryFn: () => actionsApi.destinations(workspaceId),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['actions'] });
  const test = useMutation({
    mutationFn: (d: ActionDestination) => actionsApi.testDestination(d.id),
    onSuccess: (r, d) =>
      setResult({
        id: d.id,
        ok: r.ok,
        text: r.ok ? t('actions.testSent') : (localizeCode(r.error_code, r.error_params, null) ?? t('actions.testFailed')),
      }),
    onError: (e, d) => setResult({ id: d.id, ok: false, text: errorMessage(e) }),
  });
  const toggle = useMutation({
    mutationFn: (d: ActionDestination) => actionsApi.patchDestination(d.id, { enabled: !d.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (d: ActionDestination) => actionsApi.removeDestination(d.id),
    onSuccess: () => {
      setRemoving(null);
      refresh();
    },
  });
  return (
    <Card
      header={
        <>
          <span>{t('actions.destinations.title')}</span>
          <HelpTip id="deploy.actionDestination" />
          {isAdmin && !adding && (
            <Button icon={Plus} className="ml-auto" onClick={() => setAdding(true)}>
              {t('actions.destinations.add')}
            </Button>
          )}
        </>
      }
    >
      <div className="space-y-2">
        {adding && (
          <div className="rounded-lg border border-ink-200 p-3 dark:border-ink-700">
            <DestinationForm
              workspaceId={workspaceId}
              trigger="prediction.completed"
              onCancel={() => setAdding(false)}
              onCreated={() => {
                setAdding(false);
                refresh();
              }}
            />
          </div>
        )}
        {list.data && list.data.length === 0 && !adding && (
          <p className="text-[13px] text-ink-500">{isAdmin ? t('actions.destinations.empty') : t('actions.wizard.askAdmin')}</p>
        )}
        {(list.data ?? []).map((d) => (
          <div key={d.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-ink-100 p-2 text-[13px] dark:border-ink-800">
            <span className="min-w-0 flex-1 truncate">
              <span className="font-medium">{d.name}</span>{' '}
              <span className="text-ink-500">
                {dyn(t, `actions.kind.${d.kind}`)}
                {d.hint ? ` - ${d.kind === 'email' ? t('actions.destinations.people', { count: Number(d.hint) }) : d.hint}` : ''}
              </span>
            </span>
            {!d.enabled && <StatusChip tone="neutral">{t('actions.off')}</StatusChip>}
            {isAdmin && (
              <div className="flex items-center gap-1">
                <Button disabled={test.isPending} onClick={() => test.mutate(d)}>
                  {t('actions.destinations.test')}
                </Button>
                <Button variant="ghost" onClick={() => toggle.mutate(d)}>
                  {d.enabled ? t('actions.destinations.disable') : t('actions.destinations.enable')}
                </Button>
                <Button variant="ghost" icon={Trash2} aria-label={t('actions.delete')} onClick={() => setRemoving(d)} />
              </div>
            )}
            {result?.id === d.id && (
              <p role="status" className={`w-full text-[12px] ${result.ok ? 'text-success-700 dark:text-success-500' : 'text-danger-700 dark:text-danger-500'}`}>
                {result.text}
              </p>
            )}
          </div>
        ))}
      </div>
      <ConfirmDialog
        open={!!removing}
        title={t('actions.destinations.deleteTitle')}
        body={t('actions.destinations.deleteBody')}
        confirmLabel={t('actions.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => setRemoving(null)}
      />
    </Card>
  );
}

function DeliveryLog({ deploymentId, canWrite }: { deploymentId: string; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ['actions', 'deliveries', deploymentId],
    queryFn: () => actionsApi.deliveries(deploymentId),
  });
  const retry = useMutation({
    mutationFn: (d: ActionDelivery) => actionsApi.retry(d.id),
    onSettled: () => void qc.invalidateQueries({ queryKey: ['actions', 'deliveries'] }),
  });
  return (
    <Card header={<span>{t('actions.log.title')}</span>}>
      {list.data && list.data.length === 0 && <p className="text-[13px] text-ink-500">{t('actions.log.empty')}</p>}
      {retry.isError && (
        <p role="alert" className="mb-2 text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(retry.error)}
        </p>
      )}
      <ul className="divide-y divide-ink-100 dark:divide-ink-800">
        {(list.data ?? []).map((d) => (
          <li key={d.id} className="flex flex-wrap items-start gap-x-3 gap-y-1 py-2 text-[13px]">
            <StatusChip tone={deliveryTone(d.status)}>{dyn(t, `actions.log.status.${d.status}`)}</StatusChip>
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium">
                {d.rule_name ?? '-'} {d.is_test && <span className="text-ink-500">({t('actions.log.test')})</span>}
              </span>
              {d.status !== 'sent' && d.error_code && (
                <span className="flex items-start gap-1 text-[12px] text-danger-700 dark:text-danger-500">
                  <CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  {localizeCode(d.error_code, d.error_params, null) ?? d.error_code}
                </span>
              )}
              <span className="block text-[11px] text-ink-500">
                {d.created_at ? formatDateTime(d.created_at) : ''} - {dyn(t, `actions.kind.${d.destination_kind}`)} - {t('actions.log.attempts', { count: d.attempts })}
              </span>
            </span>
            {canWrite && d.retryable && (
              <Button icon={RotateCw} disabled={retry.isPending} onClick={() => retry.mutate(d)}>
                {t('actions.log.retry')}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
