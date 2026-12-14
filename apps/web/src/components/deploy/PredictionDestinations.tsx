/** Write-back destinations of a deployment's prediction table: customer-database tables, insert or merge on keys. */
import { useState } from 'react';
import { Database, Send, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { connectionsApi, predSinkApi } from '@/api/endpoints';
import type { PredSinkDestination } from '@/api/predSinkTypes';
import {
  destProblem,
  destToBody,
  emptyDestForm,
  isWritableKind,
  type DestForm,
} from '@/components/deploy/predSink.helpers';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { Button } from '@/components/ui/Button';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

function WriteAllowed({ workspaceId, connectionId, isAdmin }: { workspaceId: string; connectionId: string; isAdmin: boolean }) {
  const { t } = useTranslation('predsink');
  const qc = useQueryClient();
  const key = ['pred-write-back', workspaceId, connectionId];
  const q = useQuery({ queryKey: key, queryFn: () => predSinkApi.writeBack(workspaceId, connectionId), retry: false });
  const [schema, setSchema] = useState<string | null>(null);
  const set = useMutation({
    mutationFn: (v: { enabled: boolean; schema: string }) =>
      predSinkApi.setWriteBack(workspaceId, connectionId, { enabled: v.enabled, allowed_schema: v.schema.trim() || null }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: key }),
  });
  if (!q.data) return null;
  const schemaValue = schema ?? q.data.allowed_schema ?? '';
  return (
    <div className="space-y-1.5 rounded-lg border border-ink-100 p-2.5 dark:border-ink-800" data-testid="write-allowed">
      <div className="flex items-center gap-2 text-[13px]">
        <WithHelp id="deploy.predWriteAllowed">{t('dest.writeAllowed')}</WithHelp>
        <Switch
          aria-label={t('dest.writeAllowed')}
          checked={q.data.enabled}
          disabled={!isAdmin || set.isPending}
          onChange={(v) => set.mutate({ enabled: v, schema: schemaValue })}
        />
        {!isAdmin && <span className="text-[12px] text-ink-500">{t('dest.adminOnly')}</span>}
      </div>
      {isAdmin && (
        <div className="max-w-xs">
          <HelpLabel help="deploy.predAllowedSchema" label={<span className="text-[12.5px]">{t('dest.allowedSchema')}</span>}>
            <input
              className={INPUT}
              value={schemaValue}
              placeholder="public"
              onChange={(e) => setSchema(e.target.value)}
              onBlur={() => {
                if (q.data && q.data.enabled && schemaValue !== (q.data.allowed_schema ?? '')) {
                  set.mutate({ enabled: true, schema: schemaValue });
                }
              }}
            />
          </HelpLabel>
        </div>
      )}
      {set.error && (
        <p role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
          {errorMessage(set.error)}
        </p>
      )}
    </div>
  );
}

function DestinationRow({
  d,
  connectionName,
  canWrite,
  onChanged,
}: {
  d: PredSinkDestination;
  connectionName: string;
  canWrite: boolean;
  onChanged: () => void;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('predsink');
  const push = useMutation({ mutationFn: () => predSinkApi.push(d.id), onSuccess: onChanged });
  const remove = useMutation({ mutationFn: () => predSinkApi.removeDestination(d.id), onSuccess: onChanged });
  const err = push.error ?? remove.error;
  return (
    <>
      {dialog}
    <li className="space-y-1 rounded-lg border border-ink-100 px-3 py-2 text-[13px] dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-2">
        <Database className="h-4 w-4 text-ink-500" aria-hidden />
        <span className="font-medium">{d.target_table}</span>
        <span className="text-ink-500">
          {connectionName} · {t(`dest.mode.${d.mode}`)}
          {d.mode === 'merge' ? ` (${d.keys.join(', ')})` : ''}
        </span>
        {d.last_status === 'ok' && (
          <span className="text-success-700 dark:text-success-500">
            {t('dest.lastOk', { rows: formatInteger(d.last_rows ?? 0), when: formatDateTime(d.last_at) })}
          </span>
        )}
        {d.last_status === 'error' && (
          <span role="alert" className="text-danger-700 dark:text-danger-400">
            {t('dest.lastError')}
            {d.last_error_code ? ` (${d.last_error_code})` : ''}
          </span>
        )}
        {canWrite && (
          <span className="ml-auto flex gap-1.5">
            <Button icon={Send} disabled={push.isPending} onClick={() => push.mutate()}>
              {t('dest.push')}
            </Button>
            <Button icon={Trash2} aria-label={t('dest.remove')} disabled={remove.isPending} onClick={() => ask({ kind: 'remove', onConfirm: () => remove.mutate() })}>
              {t('dest.remove')}
            </Button>
          </span>
        )}
      </div>
      {err && (
        <p role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
          {errorMessage(err)}
        </p>
      )}
    </li>
    </>
  );
}

export function PredictionDestinations({
  deploymentId,
  workspaceId,
  destinations,
  canWrite,
  isAdmin,
  disabledByCap,
}: {
  deploymentId: string;
  workspaceId: string;
  destinations: PredSinkDestination[];
  canWrite: boolean;
  isAdmin: boolean;
  disabledByCap?: boolean;
}) {
  const { t } = useTranslation('predsink');
  const tx = t as unknown as (key: string, options?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const [f, setF] = useState<DestForm>(emptyDestForm());
  const conns = useQuery({
    queryKey: ['connections', workspaceId],
    queryFn: () => connectionsApi.list(workspaceId),
    retry: false,
  });
  const writable = (conns.data ?? []).filter((c) => isWritableKind(c.kind));
  const names = new Map((conns.data ?? []).map((c) => [c.id, c.name]));
  const changed = () => void qc.invalidateQueries({ queryKey: ['pred-sink', deploymentId] });
  const add = useMutation({
    mutationFn: () => predSinkApi.addDestination(deploymentId, destToBody(f)),
    onSuccess: () => {
      setF(emptyDestForm());
      changed();
    },
  });
  const problem = destProblem(f);
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
        <WithHelp id="deploy.predDestinations">{t('dest.title')}</WithHelp>
      </div>
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('dest.intro')}</p>
      {destinations.length === 0 ? (
        <p className="text-[13px] text-ink-500">{t('dest.none')}</p>
      ) : (
        <ul className="space-y-2" aria-label={t('dest.title')}>
          {destinations.map((d) => (
            <DestinationRow key={d.id} d={d} connectionName={names.get(d.connection_id) ?? d.connection_id} canWrite={canWrite} onChanged={changed} />
          ))}
        </ul>
      )}
      {canWrite && (
        <div className="space-y-2.5 rounded-lg border border-dashed border-ink-200 p-3 dark:border-ink-700">
          {conns.isSuccess && writable.length === 0 ? (
            <p className="text-[13px] text-ink-500">{t('dest.noConnections')}</p>
          ) : (
            <>
              <div className="grid gap-2.5 sm:grid-cols-2">
                <HelpLabel help="deploy.predDestinations" label={<span className="text-[12.5px]">{t('dest.connection')}</span>}>
                  <select
                    className={INPUT}
                    value={f.connectionId}
                    onChange={(e) => setF({ ...f, connectionId: e.target.value })}
                  >
                    <option value="">{t('dest.pick')}</option>
                    {writable.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.kind})
                      </option>
                    ))}
                  </select>
                </HelpLabel>
                <HelpLabel help="deploy.predSinkTable" label={<span className="text-[12.5px]">{t('dest.table')}</span>}>
                  <input
                    className={INPUT}
                    value={f.table}
                    placeholder="analytics.ml_predictions"
                    onChange={(e) => setF({ ...f, table: e.target.value })}
                  />
                </HelpLabel>
                <HelpLabel help="deploy.predDestMode" label={<span className="text-[12.5px]">{t('dest.modeLabel')}</span>}>
                  <select
                    className={INPUT}
                    value={f.mode}
                    onChange={(e) => setF({ ...f, mode: e.target.value as DestForm['mode'] })}
                  >
                    <option value="merge">{t('dest.mode.merge')}</option>
                    <option value="append">{t('dest.mode.append')}</option>
                  </select>
                </HelpLabel>
                {f.mode === 'merge' && (
                  <HelpLabel help="deploy.predDestKeys" label={<span className="text-[12.5px]">{t('dest.keys')}</span>}>
                    <input className={INPUT} value={f.keys} onChange={(e) => setF({ ...f, keys: e.target.value })} />
                  </HelpLabel>
                )}
              </div>
              <div className="flex items-center gap-1.5 text-[13px]">
                <input
                  id="pred-dest-create"
                  type="checkbox"
                  checked={f.create}
                  onChange={(e) => setF({ ...f, create: e.target.checked })}
                />
                <label htmlFor="pred-dest-create">{t('dest.create')}</label>
                <HelpTip id="deploy.predDestCreate" />
              </div>
              {f.connectionId && <WriteAllowed workspaceId={workspaceId} connectionId={f.connectionId} isAdmin={isAdmin} />}
              <p className="text-[12.5px] text-ink-500">{t('dest.safe')}</p>
              {disabledByCap && <p className="text-[12.5px] text-ink-500">{t('dest.capReached')}</p>}
              {problem && f.connectionId && f.table && (
                <p className="text-[12.5px] text-ink-500">{tx(`problems.${problem}`)}</p>
              )}
              <Button
                variant="primary"
                disabled={problem !== null || add.isPending || disabledByCap}
                onClick={() => add.mutate()}
              >
                {t('dest.add')}
              </Button>
              {add.error && (
                <p role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
                  {errorMessage(add.error)}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
