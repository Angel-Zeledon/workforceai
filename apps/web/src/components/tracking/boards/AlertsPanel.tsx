/** Threshold alerts on run metrics: the rules of a workspace, their breaches, and a form to add one. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BellRing, Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingBoardsApi, type AlertChannel, type AlertOp, type AlertRule } from '@/api/trackingBoards';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

const OPS: AlertOp[] = ['gt', 'gte', 'lt', 'lte'];
const SYMBOL: Record<AlertOp, string> = { gt: '>', gte: '≥', lt: '<', lte: '≤' };

export function AlertsPanel({ wsId, canWrite }: { wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('boards');
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [toDelete, setToDelete] = useState<AlertRule | null>(null);
  const rules = useQuery({ queryKey: ['tracking-alert-rules', wsId], queryFn: () => trackingBoardsApi.listRules(wsId) });
  const events = useQuery({
    queryKey: ['tracking-alert-events', wsId],
    queryFn: () => trackingBoardsApi.listEvents(wsId),
    refetchInterval: 15000,
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['tracking-alert-rules', wsId] });
    void qc.invalidateQueries({ queryKey: ['tracking-alert-events', wsId] });
  };
  const toggle = useMutation({
    mutationFn: (r: AlertRule) => trackingBoardsApi.patchRule(r.id, { enabled: !r.enabled }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (r: AlertRule) => trackingBoardsApi.deleteRule(r.id),
    onSuccess: () => {
      setToDelete(null);
      refresh();
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-ink-600 dark:text-ink-300">
          <WithHelp id="workspace.trkAlerts">{t('alerts.intro')}</WithHelp>
        </p>
        {canWrite && (
          <button type="button" className="btn-primary inline-flex items-center gap-1.5" onClick={() => setCreating(true)}>
            <Plus className="h-4 w-4" aria-hidden />
            {t('alerts.new')}
          </button>
        )}
      </div>
      {(rules.data ?? []).length === 0 && !rules.isLoading ? (
        <EmptyState
          icon={BellRing}
          title={t('alerts.emptyTitle')}
          description={t('alerts.emptyBody')}
          action={canWrite ? { label: t('alerts.new'), onClick: () => setCreating(true), icon: Plus } : undefined}
        />
      ) : (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead className="border-b border-ink-200 text-ink-500 dark:border-ink-800">
              <tr>
                <th className="px-4 py-2 text-left font-medium">{t('alerts.name')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('alerts.condition')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('alerts.channels')}</th>
                <th className="px-4 py-2 text-left font-medium">{t('alerts.lastFired')}</th>
                {canWrite && <th className="px-4 py-2" />}
              </tr>
            </thead>
            <tbody>
              {(rules.data ?? []).map((r) => (
                <tr key={r.id} className="border-b border-ink-100 last:border-0 dark:border-ink-800">
                  <td className="px-4 py-2 font-medium">{r.name}</td>
                  <td className="px-4 py-2 font-mono text-xs">
                    {r.metric_key} {SYMBOL[r.op]} {r.threshold}
                    {r.consecutive > 1 ? ` × ${r.consecutive}` : ''}
                  </td>
                  <td className="px-4 py-2">{r.channels.map((c) => c.kind).join(', ') || t('alerts.noChannels')}</td>
                  <td className="px-4 py-2 text-ink-600 dark:text-ink-300">{r.last_fired_at ? formatDateTime(r.last_fired_at) : t('alerts.never')}</td>
                  {canWrite && (
                    <td className="px-4 py-2 text-right">
                      <span className="inline-flex gap-2">
                        <button type="button" className="btn-secondary" onClick={() => toggle.mutate(r)}>
                          {r.enabled ? t('alerts.pause') : t('alerts.resume')}
                        </button>
                        <button type="button" className="btn-secondary" aria-label={t('alerts.deleteNamed', { name: r.name })} onClick={() => setToDelete(r)}>
                          {t('alerts.delete')}
                        </button>
                      </span>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold">{t('alerts.eventsTitle')}</h2>
        {(events.data ?? []).length === 0 ? (
          <p className="text-sm text-ink-500">{t('alerts.noEvents')}</p>
        ) : (
          <ul className="card divide-y divide-ink-100 p-0 dark:divide-ink-800">
            {(events.data ?? []).map((e) => (
              <li key={e.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2 text-sm">
                <span className={e.status === 'open' ? 'pill-danger' : 'pill'}>{t(`alerts.status.${e.status}`)}</span>
                <span className="font-medium">{e.rule_name}</span>
                <a className="text-accent-600 hover:underline dark:text-accent-400" href={`/runs/${e.run_id}`}>
                  {e.run_id.slice(0, 8)}
                </a>
                <span className="font-mono text-xs">
                  {e.metric_key} = {e.value} ({t('alerts.step', { step: e.step })})
                </span>
                <span className="text-ink-500">{e.opened_at ? formatDateTime(e.opened_at) : ''}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {creating && <RuleDialog wsId={wsId} onClose={() => setCreating(false)} onDone={() => { setCreating(false); refresh(); }} />}
      <ConfirmDialog
        open={toDelete !== null}
        title={t('alerts.deleteTitle')}
        body={t('alerts.deleteBody', { name: toDelete?.name ?? '' })}
        confirmLabel={t('alerts.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete)}
        onClose={() => setToDelete(null)}
      />
    </div>
  );
}

function RuleDialog({ wsId, onClose, onDone }: { wsId: string; onClose: () => void; onDone: () => void }) {
  const { t } = useTranslation('boards');
  const [name, setName] = useState('');
  const [metric, setMetric] = useState('');
  const [op, setOp] = useState<AlertOp>('gt');
  const [threshold, setThreshold] = useState('');
  const [consecutive, setConsecutive] = useState('1');
  const [email, setEmail] = useState('');
  const [url, setUrl] = useState('');
  const [kind, setKind] = useState<'slack' | 'webhook'>('slack');
  const channels: AlertChannel[] = [];
  const addrs = email.split(',').map((a) => a.trim()).filter(Boolean);
  if (addrs.length) channels.push({ kind: 'email', config: { to: addrs } });
  if (url.trim()) channels.push({ kind, config: kind === 'slack' ? { webhook_url: url.trim() } : { url: url.trim() } });
  const valid = name.trim() && metric.trim() && threshold.trim() !== '' && !Number.isNaN(Number(threshold));
  const create = useMutation({
    mutationFn: () =>
      trackingBoardsApi.createRule(wsId, {
        name: name.trim(),
        metric_key: metric.trim(),
        op,
        threshold: Number(threshold),
        consecutive: Math.max(1, Math.min(1000, Number(consecutive) || 1)),
        channels,
      }),
    onSuccess: onDone,
  });
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('alerts.newTitle')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('actions.cancel')}
          </button>
          <button type="button" className="btn-primary" disabled={!valid || create.isPending} onClick={() => create.mutate()}>
            {t('alerts.create')}
          </button>
        </>
      }
    >
      <div className="space-y-3">
        <label className="field">
          <span className="muted small">{t('alerts.name')}</span>
          <input className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="field">
          <span className="muted small">{t('alerts.metric')}</span>
          <input className="input" value={metric} placeholder="val_loss" onChange={(e) => setMetric(e.target.value)} />
        </label>
        <div className="flex gap-2">
          <label className="field">
            <span className="muted small">{t('alerts.operator')}</span>
            <select className="input" value={op} onChange={(e) => setOp(e.target.value as AlertOp)}>
              {OPS.map((o) => (
                <option key={o} value={o}>
                  {SYMBOL[o]} {t(`alerts.ops.${o}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="muted small">{t('alerts.threshold')}</span>
            <input className="input" inputMode="decimal" value={threshold} onChange={(e) => setThreshold(e.target.value)} />
          </label>
          <label className="field">
            <span className="muted small">{t('alerts.consecutive')}</span>
            <input className="input" type="number" min={1} max={1000} value={consecutive} onChange={(e) => setConsecutive(e.target.value)} />
          </label>
        </div>
        <label className="field">
          <span className="muted small">{t('alerts.email')}</span>
          <input className="input" value={email} placeholder="me@example.com, team@example.com" onChange={(e) => setEmail(e.target.value)} />
        </label>
        <div className="flex gap-2">
          <label className="field">
            <span className="muted small">{t('alerts.hook')}</span>
            <select className="input" value={kind} onChange={(e) => setKind(e.target.value as 'slack' | 'webhook')}>
              <option value="slack">Slack</option>
              <option value="webhook">Webhook</option>
            </select>
          </label>
          <label className="field grow">
            <span className="muted small">{t('alerts.url')}</span>
            <input className="input" value={url} placeholder="https://" onChange={(e) => setUrl(e.target.value)} />
          </label>
        </div>
        {create.isError && (
          <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
            {errorMessage(create.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
