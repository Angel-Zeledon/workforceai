/**
 * "Send to CRM": write a deployment's scored list to HubSpot, Shopify or WooCommerce.
 *
 * Pick the destination, the people to score and the id column, optionally a control group
 * (retention models suggest one), see the counts and sample rows, confirm, then follow the push
 * in the history. Opted-out people are never written; the control group is written as `control`.
 * A real push runs in the background; the history polls while one is waiting or running.
 */

import { useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CircleAlert, Send } from 'lucide-react';
import { errorMessage } from '@/api/client';
import {
  CRM_KINDS,
  crmPushApi,
  crmTarget,
  isLive,
  type CrmPushBody,
  type CrmPushCounts,
  type CrmPushPreview,
  type CrmPushRun,
  type CrmPushStatus,
} from '@/api/crmPush';
import { connectionsApi, dataSourcesApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { StatusChip, type ChipTone } from './StatusChip';

export interface CrmPushTabProps {
  deploymentId: string;
  workspaceId: string;
  active: boolean;
  canWrite: boolean;
  /** Control group the form starts with (10 for retention models); the user may set 0. */
  defaultControlPct?: number;
  /** History poll interval while a push is waiting or running (ms). */
  pollMs?: number;
}

const TONE: Record<CrmPushStatus, ChipTone> = {
  queued: 'neutral',
  running: 'accent',
  cancelling: 'warn',
  succeeded: 'success',
  partial: 'warn',
  failed: 'danger',
  cancelled: 'neutral',
};

const WARNINGS = ['no_action_rule', 'control_group_suggested', 'control_group_used_before', 'no_reason_codes'] as const;
/** Destination field for the reasons of a 'no' (deployments with reason codes on). */
const REASONS_FIELD = 'mymlflow_reasons';

export function CrmPushTab({
  deploymentId,
  workspaceId,
  active,
  canWrite,
  defaultControlPct = 0,
  pollMs = 3000,
}: CrmPushTabProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const ids = { conn: useId(), src: useId(), col: useId(), pct: useId() };
  const [connectionId, setConnectionId] = useState('');
  const [sourceId, setSourceId] = useState('');
  const [idColumn, setIdColumn] = useState('');
  const [idIsEmail, setIdIsEmail] = useState(false);
  const [pct, setPct] = useState(String(defaultControlPct));
  const [withReasons, setWithReasons] = useState(false);
  const [preview, setPreview] = useState<CrmPushPreview | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const connections = useQuery({
    queryKey: ['workspaces', workspaceId, 'connections'],
    queryFn: () => connectionsApi.list(workspaceId),
  });
  const sources = useQuery({
    queryKey: ['workspaces', workspaceId, 'data-sources'],
    queryFn: () => dataSourcesApi.list(workspaceId),
  });
  const runsKey = ['crm-pushes', deploymentId] as const;
  const runs = useQuery({
    queryKey: runsKey,
    queryFn: () => crmPushApi.list(deploymentId),
    refetchInterval: (q) => (q.state.data?.some((r) => isLive(r.status)) ? pollMs : false),
  });

  const destinations = (connections.data ?? []).filter((c) => (CRM_KINDS as readonly string[]).includes(c.kind));
  const connection = destinations.find((c) => c.id === connectionId);
  const hubspot = connection?.kind === 'hubspot' || connection?.kind === 'klaviyo'; // ids may be e-mails
  const controlPct = Math.min(50, Math.max(0, Math.trunc(Number(pct) || 0)));
  const ready = !!connection && !!sourceId && idColumn.trim() !== '';

  const body = (dry: boolean, confirm?: number): CrmPushBody => ({
    connection_id: connectionId,
    data_source_id: sourceId,
    target: crmTarget(connection?.kind ?? ''),
    id_column: idColumn.trim(),
    id_property: hubspot && idIsEmail ? 'email' : null,
    control_pct: controlPct,
    dry_run: dry,
    ...(withReasons ? { reasons_field: REASONS_FIELD } : {}),
    ...(confirm === undefined ? {} : { confirm_write: confirm }),
  });
  const forget = () => {
    setPreview(null);
    setNote(null);
  };

  const count = useMutation({
    mutationFn: () => crmPushApi.send(deploymentId, body(true)),
    onMutate: () => setNote(null),
    onSuccess: setPreview,
  });
  const send = useMutation({
    mutationFn: (n: number) => crmPushApi.send(deploymentId, body(false, n)),
    onSuccess: () => {
      setPreview(null);
      setNote(t('crm.started'));
      void qc.invalidateQueries({ queryKey: runsKey });
    },
  });

  const header = (
    <>
      <Send className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
      <span>{t('crm.title')}</span>
      <HelpTip id="deploy.crmPush" />
    </>
  );
  const err = count.error ?? send.error;
  const tooMany = preview !== null && preview.counts.to_write > preview.max_people;
  const editable = canWrite && active;

  return (
    <div className="space-y-5">
      <Card header={header}>
        <div className="space-y-3 text-[13px] text-ink-700 dark:text-ink-200">
          <p className="text-[12px] text-ink-500 dark:text-ink-400">{t('crm.intro')}</p>
          {!canWrite && <p>{t('crm.readOnly')}</p>}
          {canWrite && !active && <p>{t('crm.inactive')}</p>}
          {editable && connections.isSuccess && destinations.length === 0 && <p>{t('crm.noConnection')}</p>}
          {editable && sources.isSuccess && (sources.data ?? []).length === 0 && <p>{t('crm.noSource')}</p>}
          {editable && destinations.length > 0 && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor={ids.conn} className="mb-1 block text-[12px] font-medium">
                  {t('crm.connection')}
                </label>
                  <HelpTip id="data.connection" />
                </div>
                <Select
                  id={ids.conn}
                  value={connectionId}
                  onChange={(v) => {
                    setConnectionId(v);
                    forget();
                  }}
                  options={[
                    { value: '', label: '-' },
                    ...destinations.map((c) => ({ value: c.id, label: `${c.name} (${c.kind})` })),
                  ]}
                />
              </div>
              <div>
                <div className="flex items-center gap-1">
                  <label htmlFor={ids.src} className="mb-1 block text-[12px] font-medium">
                  {t('crm.dataSource')}
                </label>
                  <HelpTip id="data.dataSource" />
                </div>
                <Select
                  id={ids.src}
                  value={sourceId}
                  onChange={(v) => {
                    setSourceId(v);
                    forget();
                  }}
                  options={[
                    { value: '', label: '-' },
                    ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name })),
                  ]}
                />
              </div>
              <div>
                <span className="inline-flex items-center gap-1"><label htmlFor={ids.col} className="mb-1 flex items-center gap-1 text-[12px] font-medium">
                  {t('crm.idColumn')}</label><HelpTip id="deploy.crmIdColumn" /></span>
                <input
                  id={ids.col}
                  value={idColumn}
                  placeholder={t('crm.idColumnPh')}
                  onChange={(e) => {
                    setIdColumn(e.target.value);
                    forget();
                  }}
                  className="w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] dark:border-ink-700 dark:bg-ink-900"
                />
                {hubspot && (
                  <div className="flex items-center gap-1">
                    <label className="mt-1.5 flex items-center gap-2 text-[12px]">
                    <Checkbox
                      checked={idIsEmail}
                      onChange={(v) => {
                        setIdIsEmail(v);
                        forget();
                      }}
                      aria-label={t('crm.idIsEmail')}
                    />
                    {t('crm.idIsEmail')}
                  </label>
                    <HelpTip id="deploy.crmIdColumn" />
                  </div>
                )}
                <span className="inline-flex items-center gap-1"><label className="mt-1.5 flex items-center gap-2 text-[12px]">
                  <Checkbox
                    checked={withReasons}
                    onChange={(v) => {
                      setWithReasons(v);
                      forget();
                    }}
                    aria-label={t('crm.withReasons', { field: REASONS_FIELD })}
                  />
                  {t('crm.withReasons', { field: REASONS_FIELD })}</label><HelpTip id="deploy.crmReasons" /></span>
              </div>
              <div>
                <span className="inline-flex items-center gap-1"><label htmlFor={ids.pct} className="mb-1 flex items-center gap-1 text-[12px] font-medium">
                  {t('crm.control')}</label><HelpTip id="deploy.controlGroup" /></span>
                <input
                  id={ids.pct}
                  type="number"
                  min={0}
                  max={50}
                  value={pct}
                  onChange={(e) => {
                    setPct(e.target.value);
                    forget();
                  }}
                  className="w-24 rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] tabular-nums dark:border-ink-700 dark:bg-ink-900"
                />
                {defaultControlPct > 0 && (
                  <p className="mt-1 text-[11px] text-ink-500 dark:text-ink-400">
                    {t('crm.controlSuggested', { pct: defaultControlPct })}
                  </p>
                )}
              </div>
            </div>
          )}
          {editable && destinations.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" disabled={!ready || count.isPending} onClick={() => count.mutate()}>
                {count.isPending ? t('crm.previewing') : t('crm.preview')}
              </Button>
              {connection && (
                <span className="text-[11px] text-ink-500 dark:text-ink-400">
                  {t('crm.fields', { score: 'mymlflow_score', decision: 'mymlflow_decision' })}
                </span>
              )}
            </div>
          )}
          {err && (
            <p role="alert" className="flex items-start gap-1.5 text-danger-700 dark:text-danger-500">
              <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              {errorMessage(err)}
            </p>
          )}
          {note && (
            <p role="status" className="text-success-700 dark:text-success-500">
              {note}
            </p>
          )}
          {preview && (
            <PreviewBlock
              preview={preview}
              kind={connection?.kind ?? ''}
              tooMany={tooMany}
              sending={send.isPending}
              onConfirm={() => send.mutate(preview.counts.to_write)}
            />
          )}
        </div>
      </Card>
      <HistoryCard runs={runs.data ?? []} deploymentId={deploymentId} canWrite={canWrite} />
    </div>
  );
}

function CountGrid({ counts }: { counts: [string, number | null | undefined][] }) {
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {counts.map(([label, n]) => (
        <div key={label} className="rounded-lg border border-ink-200 px-2.5 py-1.5 dark:border-ink-700">
          <dt className="text-[11px] text-ink-500 dark:text-ink-400">{label}</dt>
          <dd className="font-mono text-base tabular-nums">{n == null ? '-' : formatInteger(n)}</dd>
        </div>
      ))}
    </dl>
  );
}

function PreviewBlock({
  preview,
  kind,
  tooMany,
  sending,
  onConfirm,
}: {
  preview: CrmPushPreview;
  kind: string;
  tooMany: boolean;
  sending: boolean;
  onConfirm: () => void;
}) {
  const { t } = useTranslation('deploy');
  const c = preview.counts;
  const warnings = preview.warnings.filter((w): w is (typeof WARNINGS)[number] =>
    (WARNINGS as readonly string[]).includes(w),
  );
  return (
    <div className="space-y-3 border-t border-ink-200 pt-3 dark:border-ink-700">
      <h3 className="text-[13px] font-semibold">{t('crm.result.title')}</h3>
      <CountGrid
        counts={[
          [t('crm.result.toWrite'), c.to_write],
          [t('crm.result.optedOut'), c.opted_out],
          [t('crm.result.control'), c.control],
          [t('crm.result.skipped'), c.skipped],
        ]}
      />
      {warnings.map((w) => (
        <p key={w} className="text-warn-700 dark:text-warn-500">
          {t(`crm.warning.${w}`, { pct: preview.suggested_control_pct })}
        </p>
      ))}
      {preview.sample.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[12px]">
            <caption className="sr-only">{t('crm.sample.title')}</caption>
            <thead>
              <tr className="text-ink-500 dark:text-ink-400">
                <th className="py-1 pr-3 font-medium">{t('crm.sample.id')}</th>
                <th className="py-1 pr-3 font-medium">{t('crm.sample.score')}</th>
                <th className="py-1 font-medium">{t('crm.sample.decision')}</th>
              </tr>
            </thead>
            <tbody>
              {preview.sample.map((r) => (
                <tr key={r.id} className="border-t border-ink-100 dark:border-ink-800">
                  <td className="py-1 pr-3 font-mono">{r.id}</td>
                  <td className="py-1 pr-3 font-mono tabular-nums">{r.score ?? '-'}</td>
                  <td className="py-1 font-mono">{r.decision ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tooMany && <p className="text-danger-700 dark:text-danger-500">{t('crm.tooMany', { max: formatInteger(preview.max_people) })}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          variant="primary"
          icon={Send}
          disabled={tooMany || sending || (c.to_write === 0 && c.opted_out === 0)}
          onClick={onConfirm}
        >
          {sending ? t('crm.sending') : t('crm.confirm', { count: c.to_write })}
        </Button>
        <span className="text-[11px] text-ink-500 dark:text-ink-400">{t('crm.confirmNote', { kind })}</span>
      </div>
    </div>
  );
}

function HistoryCard({
  runs,
  deploymentId,
  canWrite,
}: {
  runs: CrmPushRun[];
  deploymentId: string;
  canWrite: boolean;
}) {
  const { t } = useTranslation('deploy');
  return (
    <Card
      header={
        <>
          <span>{t('crm.history.title')}</span>
          <HelpTip id="deploy.crmCleared" />
        </>
      }
    >
      {runs.length === 0 ? (
        <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('crm.history.empty')}</p>
      ) : (
        <ul className="space-y-3">
          {runs.map((r) => (
            <RunRow key={r.id} run={r} deploymentId={deploymentId} canWrite={canWrite} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function RunRow({ run, deploymentId, canWrite }: { run: CrmPushRun; deploymentId: string; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => crmPushApi.cancel(deploymentId, run.id),
    onSettled: () => void qc.invalidateQueries({ queryKey: ['crm-pushes', deploymentId] }),
  });
  const c: CrmPushCounts | null = run.counts;
  const pairs: [string, number | null | undefined][] = c
    ? [
        [t('crm.history.written'), c.written],
        [t('crm.result.skipped'), c.skipped],
        [t('crm.result.optedOut'), c.opted_out],
        [t('crm.result.control'), c.control],
        [t('crm.history.suppressedAtDestination'), c.suppressed_at_destination ?? 0],
        [t('crm.history.cleared'), c.cleared ?? 0],
        [t('crm.history.failed'), c.failed],
      ]
    : [];
  return (
    <li className="space-y-1.5 text-[13px]">
      <div className="flex flex-wrap items-center gap-2">
        <StatusChip tone={TONE[run.status]}>{t(`crm.status.${run.status}`)}</StatusChip>
        <span className="font-mono text-[12px]">{run.kind}</span>
        <span className="text-[12px] text-ink-500 dark:text-ink-400">{formatDateTime(run.created_at)}</span>
        {c?.progress && isLive(run.status) && (
          <span className="text-[12px]">
            {t('crm.history.progress', {
              done: formatInteger(c.progress.done),
              total: formatInteger(c.progress.total),
            })}
          </span>
        )}
      </div>
      {canWrite && (run.status === 'queued' || run.status === 'running') && (
        <Button disabled={cancel.isPending} onClick={() => cancel.mutate()}>
          {t('crm.history.cancel')}
        </Button>
      )}
      {cancel.error && (
        <p role="alert" className="text-danger-700 dark:text-danger-500">
          {errorMessage(cancel.error)}
        </p>
      )}
      {pairs.length > 0 && <CountGrid counts={pairs} />}
      {run.status === 'failed' && <p className="text-danger-700 dark:text-danger-500">{t('crm.stopped')}</p>}
      {!!c?.unsure && (
        <p className="text-[12px] text-warn-700 dark:text-warn-500">
          {t('crm.history.unsure')}: {formatInteger(c.unsure)}
        </p>
      )}
      {run.errors && run.errors.length > 0 && (
        <details className="text-[12px]">
          <summary className="cursor-pointer">{t('crm.history.errors')}</summary>
          <ul className="mt-1 list-disc pl-5">
            {run.errors.slice(0, 5).map((e, i) => (
              <li key={`${i}-${e.error}`}>
                {e.id ? <span className="font-mono">{e.id}: </span> : null}
                {e.error}
              </li>
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}
