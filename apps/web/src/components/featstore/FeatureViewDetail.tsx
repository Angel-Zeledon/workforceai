/**
 * One feature view: features with statistics and drift, freshness and refreshes,
 * versions, what uses it, and a try-out of the online values.
 */
import { useState, type ReactNode } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { Archive, ArchiveRestore, RefreshCw, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { featureStoreApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { Tabs } from '@/components/ui/Tabs';
import { formatDateTime, formatDecimal, formatInteger, formatPercent } from '@/i18n/format';
import type { FeatureView, FeatureViewStats, OnlineResponse } from './featstoreTypes';
import { FreshnessPill } from './FreshnessPill';
import { OnlineStorePanel, StreamsPanel } from './FeaturePlatformPanels';
import {
  ONLINE_STATUS_LABEL,
  SCHEDULE_OPTIONS,
  refreshErrorSentence,
  useLookbackLabel,
  useScheduleLabel,
} from './featstoreUi';
import { useConfirmAction } from '@/components/useConfirmAction';

type DetailTab = 'features' | 'freshness' | 'store' | 'streams' | 'versions' | 'lineage' | 'try';

const TRIGGER_LABEL = {
  manual: 'featureStore.detail.trigger.manual',
  schedule: 'featureStore.detail.trigger.schedule',
} as const;

export function FeatureViewDetail({
  viewId,
  canWrite,
  onDeleted,
}: {
  viewId: string;
  canWrite: boolean;
  onDeleted: () => void;
}) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const [tab, setTab] = useState<DetailTab>('features');
  const lookbackLabel = useLookbackLabel();
  const scheduleLabel = useScheduleLabel();

  const view = useQuery({
    queryKey: ['feature-view', viewId],
    queryFn: () => featureStoreApi.get(viewId),
  });
  const refreshAll = () => {
    void qc.invalidateQueries({ queryKey: ['feature-view', viewId] });
    void qc.invalidateQueries({ queryKey: ['feature-views'] });
    void qc.invalidateQueries({ queryKey: ['feature-view-runs', viewId] });
  };
  const materialize = useMutation({
    mutationFn: () => featureStoreApi.materialize(viewId),
    onSettled: refreshAll,
  });
  const update = useMutation({
    mutationFn: (body: Parameters<typeof featureStoreApi.update>[1]) => featureStoreApi.update(viewId, body),
    onSuccess: refreshAll,
  });
  const remove = useMutation({
    mutationFn: () => featureStoreApi.remove(viewId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['feature-views'] });
      onDeleted();
    },
  });

  if (view.isError) return <RetryErrorCard error={view.error} onRetry={() => void view.refetch()} />;
  const v = view.data;
  if (!v) return <Card><p className="text-sm text-ink-500">{t('featureStore.loading')}</p></Card>;

  const editable = canWrite && v.is_latest;
  const archived = v.status === 'archived';

  return (
    <>
      {dialog}
    <Card
      header={
        <>
          <span className="min-w-0 truncate text-base">{v.name}</span>
          <span className="pill-neutral">{t('featureStore.version', { version: v.version })}</span>
          <FreshnessPill freshness={v.freshness} />
          {archived ? <span className="pill-neutral">{t('featureStore.archived')}</span> : null}
          <div className="ml-auto flex flex-wrap gap-1.5">
            {editable && v.online_enabled && !archived ? (
              <Button icon={RefreshCw} disabled={materialize.isPending} onClick={() => materialize.mutate()}>
                {materialize.isPending ? t('featureStore.detail.refreshing') : t('featureStore.detail.refresh')}
              </Button>
            ) : null}
            {editable ? (
              <Button
                icon={archived ? ArchiveRestore : Archive}
                disabled={update.isPending}
                onClick={() => update.mutate({ status: archived ? 'active' : 'archived' })}
              >
                {archived ? t('featureStore.detail.restore') : t('featureStore.detail.archive')}
              </Button>
            ) : null}
            {canWrite ? (
              <Button
                variant="ghost"
                className="text-danger-600 dark:text-danger-400"
                icon={Trash2}
                disabled={remove.isPending}
                onClick={() => {
                  ask({ kind: 'delete', name: v.name, body: t('featureStore.detail.deleteConfirm', { name: v.name }), onConfirm: () => remove.mutate() });
                }}
              >
                {t('featureStore.detail.delete')}
              </Button>
            ) : null}
          </div>
        </>
      }
    >
      <div className="space-y-3">
        {v.description ? <p className="text-sm text-ink-700 dark:text-ink-200">{v.description}</p> : null}
        <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-[13px] sm:grid-cols-2">
          <Fact label={t('featureStore.detail.dataset')}>
            {v.data_source_id ? (
              <Link className="text-accent-600 hover:underline dark:text-accent-400" to={`/workspaces/${v.workspace_id}/datasets/${v.data_source_id}`}>
                {v.data_source_name ?? v.data_source_id}
              </Link>
            ) : (
              '—'
            )}
          </Fact>
          <Fact label={<WithHelp id="data.entityKey">{t('featureStore.keys')}</WithHelp>}>{v.entity_keys.join(', ')}</Fact>
          <Fact label={<WithHelp id="data.eventTime">{t('featureStore.detail.time')}</WithHelp>}>
            {v.timestamp_column ?? t('featureStore.create.noTime')}
          </Fact>
          <Fact label={<WithHelp id="data.featureLookback">{t('featureStore.create.lookback')}</WithHelp>}>
            {lookbackLabel(v.ttl_seconds)}
          </Fact>
          <Fact label={t('featureStore.detail.owner')}>{v.owner_name ?? '—'}</Fact>
          <Fact label={t('featureStore.create.tags')}>{v.tags.length ? v.tags.join(', ') : '—'}</Fact>
        </dl>
        {!v.is_latest ? (
          <p className="text-xs text-warn-700 dark:text-warn-400">{t('featureStore.detail.notLatest', { version: v.version })}</p>
        ) : null}
        {!v.online_enabled ? <p className="text-xs text-ink-500">{t('featureStore.detail.offline')}</p> : null}
        {materialize.isError ? <p className="error">{errorMessage(materialize.error)}</p> : null}
        {update.isError ? <p className="error">{errorMessage(update.error)}</p> : null}
        {remove.isError ? <p className="error">{errorMessage(remove.error)}</p> : null}

        <Tabs<DetailTab>
          aria-label={v.name}
          value={tab}
          onChange={setTab}
          tabs={[
            { value: 'features', label: t('featureStore.detail.tabs.features') },
            { value: 'freshness', label: t('featureStore.detail.tabs.freshness') },
            { value: 'store', label: t('featureStore.platform.tabs.store'), disabled: !v.online_enabled },
            { value: 'streams', label: t('featureStore.platform.tabs.streams'), disabled: !v.online_enabled },
            { value: 'versions', label: t('featureStore.detail.tabs.versions') },
            { value: 'lineage', label: t('featureStore.detail.tabs.lineage') },
            { value: 'try', label: t('featureStore.detail.tabs.try'), disabled: !v.online_enabled },
          ]}
        >
          {tab === 'features' && <FeaturesTable view={v} stats={v.stats ?? null} />}
          {tab === 'freshness' && (
            <FreshnessPanel
              view={v}
              editable={editable && v.online_enabled && !archived}
              scheduleLabel={scheduleLabel}
              saving={update.isPending}
              onSchedule={(minutes) =>
                update.mutate(minutes ? { schedule: { every_minutes: Number(minutes) } } : { clear_schedule: true })
              }
            />
          )}
          {tab === 'store' && <OnlineStorePanel view={v} editable={editable && !archived} />}
          {tab === 'streams' && <StreamsPanel view={v} editable={editable && !archived} />}
          {tab === 'versions' && <VersionsPanel viewId={v.id} />}
          {tab === 'lineage' && <LineagePanel viewId={v.id} workspaceId={v.workspace_id} />}
          {tab === 'try' && <TryPanel view={v} />}
        </Tabs>
      </div>
    </Card>
    </>
  );
}

function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-w-0 gap-2">
      <dt className="shrink-0 text-ink-500">{label}</dt>
      <dd className="min-w-0 truncate text-ink-800 dark:text-ink-100">{children}</dd>
    </div>
  );
}

function FeaturesTable({ view, stats }: { view: FeatureView; stats: FeatureViewStats | null }) {
  const { t } = useTranslation('data');
  const drift = stats?.drift?.features ?? {};
  return (
    <div className="space-y-2 pt-3">
      {!stats ? <p className="text-xs text-ink-500">{t('featureStore.detail.noStats')}</p> : null}
      <div className="overflow-x-auto">
        <table className="min-w-full text-left text-[13px]">
          <thead className="text-xs text-ink-500">
            <tr>
              <th className="px-2 py-1 font-medium">{t('featureStore.detail.feature')}</th>
              <th className="px-2 py-1 font-medium">{t('featureStore.detail.type')}</th>
              <th className="px-2 py-1 font-medium">{t('featureStore.detail.missing')}</th>
              <th className="px-2 py-1 font-medium">{t('featureStore.detail.values')}</th>
              <th className="px-2 py-1 font-medium">
                <WithHelp id="data.featureDrift">{t('featureStore.detail.psi')}</WithHelp>
              </th>
            </tr>
          </thead>
          <tbody>
            {view.features.map((f) => {
              const s = stats?.features[f.name];
              const d = drift[f.name];
              return (
                <tr key={f.name} className="border-t border-ink-100 align-top dark:border-ink-800">
                  <td className="px-2 py-1.5">
                    <span className="font-medium">{f.name}</span>
                    {f.description ? <span className="block text-xs text-ink-500">{f.description}</span> : null}
                  </td>
                  <td className="px-2 py-1.5 text-ink-600 dark:text-ink-300">{f.dtype}</td>
                  <td className="px-2 py-1.5 tabular-nums">{s ? formatPercent(s.null_share) : '—'}</td>
                  <td className="px-2 py-1.5 tabular-nums">
                    {!s
                      ? '—'
                      : s.kind === 'numeric'
                        ? t('featureStore.detail.range', {
                            min: formatDecimal(s.min, 3),
                            max: formatDecimal(s.max, 3),
                            mean: formatDecimal(s.mean, 3),
                          })
                        : s.top.slice(0, 3).map((x) => x.value).join(', ')}
                  </td>
                  <td className="px-2 py-1.5 tabular-nums">
                    {!d ? (
                      '—'
                    ) : d.psi === null || d.psi === undefined ? (
                      <span className="text-ink-500">{t('featureStore.detail.insufficient')}</span>
                    ) : (
                      <span className={d.drifted ? 'pill-warn' : ''}>
                        {formatDecimal(d.psi, 3)}
                        {d.drifted ? ` · ${t('featureStore.detail.drifted')}` : ''}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function FreshnessPanel({
  view,
  editable,
  scheduleLabel,
  saving,
  onSchedule,
}: {
  view: FeatureView;
  editable: boolean;
  scheduleLabel: (every: number | undefined, cron: string | undefined) => string;
  saving: boolean;
  onSchedule: (minutes: string) => void;
}) {
  const { t } = useTranslation('data');
  const runs = useQuery({
    queryKey: ['feature-view-runs', view.id],
    queryFn: () => featureStoreApi.materializations(view.id),
  });
  const f = view.freshness;
  const current = view.schedule?.every_minutes ? String(view.schedule.every_minutes) : '';
  const known = SCHEDULE_OPTIONS.some((o) => o.value === current);
  return (
    <div className="space-y-3 pt-3 text-[13px]">
      <dl className="grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
        <Fact label={<WithHelp id="data.featureFreshness">{t('featureStore.detail.state')}</WithHelp>}>
          <FreshnessPill freshness={f} />
        </Fact>
        <Fact label={t('featureStore.detail.lastRefresh')}>
          {f.last_materialized_at ? formatDateTime(f.last_materialized_at) : '—'}
        </Fact>
        <Fact label={t('featureStore.detail.newestEvent')}>
          {f.newest_event_at ? formatDateTime(f.newest_event_at) : '—'}
        </Fact>
        <Fact label={t('featureStore.detail.onlineRows')}>{formatInteger(view.online_row_count)}</Fact>
      </dl>
      {f.last_error_code ? (
        <p className="error" data-testid="refresh-error">
          {t('featureStore.detail.lastError')} {refreshErrorSentence(f.last_error_code, f.last_error_params) ?? ''}
        </p>
      ) : null}
      <div className="max-w-xs">
        <div className="flex items-center gap-1">
          <label className="field" htmlFor={`fv-sched-${view.id}`}>
          {t('featureStore.create.schedule')}
        </label>
          <HelpTip id="data.autoRefresh" />
        </div>
        {editable ? (
          <Select
            id={`fv-sched-${view.id}`}
            value={current}
            disabled={saving}
            onChange={onSchedule}
            options={[
              ...SCHEDULE_OPTIONS.map((o) => ({ value: o.value, label: t(o.label) })),
              ...(known ? [] : [{ value: current, label: scheduleLabel(view.schedule?.every_minutes, view.schedule?.cron) }]),
            ]}
          />
        ) : (
          <p id={`fv-sched-${view.id}`}>{scheduleLabel(view.schedule?.every_minutes, view.schedule?.cron)}</p>
        )}
      </div>
      <div>
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-500">{t('featureStore.detail.history')}</h4>
        {runs.isError ? <RetryErrorCard error={runs.error} onRetry={() => void runs.refetch()} /> : null}
        {runs.data && runs.data.length === 0 ? <p className="text-xs text-ink-500">{t('featureStore.detail.noHistory')}</p> : null}
        <ul className="divide-y divide-ink-100 dark:divide-ink-800">
          {(runs.data ?? []).slice(0, 10).map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 py-1.5">
              <span className={r.status === 'ok' ? 'pill-success' : r.status === 'error' ? 'pill-danger' : 'pill-neutral'}>
                {r.status === 'ok'
                  ? t('featureStore.detail.runOk')
                  : r.status === 'error'
                    ? t('featureStore.detail.runError')
                    : t('featureStore.detail.runRunning')}
              </span>
              <span className="text-ink-600 dark:text-ink-300">{r.started_at ? formatDateTime(r.started_at) : '—'}</span>
              <span className="text-xs text-ink-500">
                {r.trigger in TRIGGER_LABEL ? t(TRIGGER_LABEL[r.trigger as keyof typeof TRIGGER_LABEL]) : r.trigger}
              </span>
              {r.status === 'ok' ? (
                <span className="text-xs text-ink-500">
                  {t('featureStore.detail.runRows', {
                    read: formatInteger(r.rows_read),
                    written: formatInteger(r.rows_written),
                  })}
                </span>
              ) : null}
              {r.status === 'error' && refreshErrorSentence(r.error_code, r.error_params) ? (
                <span className="basis-full text-xs text-danger-700 dark:text-danger-400">
                  {refreshErrorSentence(r.error_code, r.error_params)}
                </span>
              ) : null}
              {r.drift?.drifted.length ? (
                <span className="pill-warn">{t('featureStore.drifted', { names: r.drift.drifted.join(', ') })}</span>
              ) : null}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function VersionsPanel({ viewId }: { viewId: string }) {
  const { t } = useTranslation('data');
  const versions = useQuery({
    queryKey: ['feature-view-versions', viewId],
    queryFn: () => featureStoreApi.versions(viewId),
  });
  if (versions.isError) return <RetryErrorCard error={versions.error} onRetry={() => void versions.refetch()} />;
  return (
    <div className="space-y-2 pt-3 text-[13px]">
      <p className="text-xs text-ink-500">
        {t('featureStore.detail.versionsHint')} <HelpTip id="data.featureVersion" />
      </p>
      <ul className="divide-y divide-ink-100 dark:divide-ink-800">
        {(versions.data ?? []).map((x) => (
          <li key={x.id} className="flex flex-wrap items-center gap-x-3 py-1.5">
            <span className="font-medium">{t('featureStore.version', { version: x.version })}</span>
            {x.is_latest ? <span className="pill-accent">{t('featureStore.detail.newest')}</span> : null}
            <span className="text-ink-600 dark:text-ink-300">{x.features.map((f) => f.name).join(', ')}</span>
            <span className="text-xs text-ink-500">{x.created_at ? formatDateTime(x.created_at) : ''}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function LineagePanel({ viewId, workspaceId }: { viewId: string; workspaceId: string }) {
  const { t } = useTranslation('data');
  const lineage = useQuery({
    queryKey: ['feature-view-lineage', viewId],
    queryFn: () => featureStoreApi.lineage(viewId),
  });
  if (lineage.isError) return <RetryErrorCard error={lineage.error} onRetry={() => void lineage.refetch()} />;
  const l = lineage.data;
  if (!l) return null;
  const empty = !l.training_sets.length && !l.models.length && !l.deployments.length && !l.experiments.length;
  const link = 'text-accent-600 hover:underline dark:text-accent-400';
  return (
    <div className="space-y-3 pt-3 text-[13px]">
      {empty ? <p className="text-xs text-ink-500">{t('featureStore.detail.lineage.none')}</p> : null}
      <LineageGroup title={t('featureStore.detail.lineage.trainingSets')} show={l.training_sets.length > 0}>
        {l.training_sets.map((s) => (
          <li key={s.id}>
            {s.data_source_id ? (
              <Link className={link} to={`/workspaces/${workspaceId}/datasets/${s.data_source_id}`}>
                {s.name}
              </Link>
            ) : (
              s.name
            )}{' '}
            <span className="text-xs text-ink-500">{s.features.join(', ')}</span>
          </li>
        ))}
      </LineageGroup>
      <LineageGroup title={t('featureStore.detail.lineage.experiments')} show={l.experiments.length + l.pipeline_specs.length > 0}>
        {l.experiments.map((e) => (
          <li key={e.id}>{e.name}</li>
        ))}
        {l.pipeline_specs.map((s) => (
          <li key={s.id}>{s.name}</li>
        ))}
      </LineageGroup>
      <LineageGroup title={t('featureStore.detail.lineage.models')} show={l.models.length > 0}>
        {l.models.map((m) => (
          <li key={m.id}>
            {m.name}
            {m.version ? ` v${m.version}` : ''}
          </li>
        ))}
      </LineageGroup>
      <LineageGroup title={t('featureStore.detail.lineage.deployments')} show={l.deployments.length > 0}>
        {l.deployments.map((d) => (
          <li key={d.id}>
            <Link className={link} to={`/deployments/${d.id}`}>
              {d.endpoint_slug}
            </Link>{' '}
            <span className="text-xs text-ink-500">
              {d.uses
                .map((u) =>
                  u === 'online_lookup'
                    ? t('featureStore.detail.lineage.onlineLookup')
                    : t('featureStore.detail.lineage.trainedOn'),
                )
                .join(' · ')}
            </span>
          </li>
        ))}
      </LineageGroup>
    </div>
  );
}

function LineageGroup({ title, show, children }: { title: string; show: boolean; children: ReactNode }) {
  if (!show) return null;
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-500">{title}</h4>
      <ul className="space-y-0.5">{children}</ul>
    </div>
  );
}

function TryPanel({ view }: { view: FeatureView }) {
  const { t } = useTranslation('data');
  const [entity, setEntity] = useState<Record<string, string>>({});
  const [result, setResult] = useState<OnlineResponse | null>(null);
  const read = useMutation({
    mutationFn: () => featureStoreApi.online(view.id, [entity]),
    onSuccess: setResult,
  });
  const ready = view.entity_keys.every((k) => (entity[k] ?? '').trim());
  const row = result?.results[0];
  return (
    <div className="space-y-3 pt-3 text-[13px]">
      <p className="text-xs text-ink-500">{t('featureStore.detail.try.hint')}</p>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) read.mutate();
        }}
      >
        {view.entity_keys.map((k) => (
          <div key={k} className="min-w-[10rem] flex-1">
            <label className="field" htmlFor={`try-${view.id}-${k}`}>
              {k}
            </label>
            <input
              id={`try-${view.id}-${k}`}
              className="input"
              value={entity[k] ?? ''}
              onChange={(e) => setEntity((m) => ({ ...m, [k]: e.target.value }))}
            />
          </div>
        ))}
        <Button type="submit" variant="primary" disabled={!ready || read.isPending}>
          {t('featureStore.detail.try.read')}
        </Button>
      </form>
      {read.isError ? <p className="error">{errorMessage(read.error)}</p> : null}
      {row ? (
        <div className="space-y-1" data-testid="online-result">
          <span className={row.status === 'found' ? 'pill-success' : 'pill-neutral'}>{t(ONLINE_STATUS_LABEL[row.status])}</span>
          {row.values ? (
            <dl className="grid grid-cols-1 gap-x-4 gap-y-0.5 sm:grid-cols-2">
              {Object.entries(row.values).map(([k, val]) => (
                <Fact key={k} label={k}>
                  {val === null || val === undefined ? '—' : String(val)}
                </Fact>
              ))}
            </dl>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
