/**
 * /workspaces/:wsId/schedules — manage drift-monitor + retrain schedules.
 *
 *   - List existing schedules with last-run state, named targets and the
 *     reason behind a failed run.
 *   - "New schedule" form: pick kind, pick target, pick a frequency
 *     (minutes / hours / days). Jobs run in UTC; the page says so.
 *   - Per-row toggle / delete / run-now, each with visible feedback.
 */

import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { buildRetrainSpec, INTERVAL_UNITS, intervalToSeconds, MIN_INTERVAL_SECONDS, summarizeCron, type CronSummary, type IntervalUnit } from './scheduleSpec';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { EmptyState } from '@/components/ui/EmptyState';
import type { TFunction } from 'i18next';
import { CalendarClock, CircleAlert, CircleCheck } from 'lucide-react';
import {
  schedulesApi,
  type Schedule,
  type ScheduleKind,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { ConfirmDeleteDialog } from '@/components/automation/ConfirmDeleteDialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { statusLabel } from '@/components/deploy/deploymentStatus';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatInterval } from '@/components/monitoring/monitoring.helpers';
import { PredSchedulesList } from '@/components/predsched/PredSchedulesList';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, intlLocale } from '@/i18n/format';
import {
  useDataSourceOptions,
  useDeploymentOptions,
  useExperimentOptions,
  useTargetNames,
} from './useScheduleTargets';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

/** A kind this build does not know (an API newer than the page) still gets a label. */
function kindLabel(t: TFunction<'automation'>, kind: string): string {
  const key = KIND_LABEL[kind as keyof typeof KIND_LABEL] ?? 'schedules.kinds.unknown';
  return t(key);
}

const KIND_LABEL = {
  retrain: 'schedules.kinds.retrain',
  drift_monitor: 'schedules.kinds.driftMonitor',
  drift_check: 'schedules.kinds.driftCheck',
  batch_predict: 'schedules.kinds.batchPredict',
  dataset_refresh: 'schedules.kinds.datasetRefresh',
  deployment_retrain: 'schedules.kinds.deploymentRetrain',
  fairness_check: 'schedules.kinds.fairnessCheck',
  feature_materialize: 'schedules.kinds.featureMaterialize',
  pipedag_run: 'schedules.kinds.pipedagRun',
} as const satisfies Record<ScheduleKind, string>;

/** The browser's time zone name ("Europe/Madrid"), for the UTC hint. */
function localZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

/** "06:00 UTC (07:00 your time)" pieces for a cron time of day. */
function utcClock(hour: number, minute: number): { utc: string; local: string } {
  const at = new Date(Date.UTC(2000, 0, 1, hour, minute));
  const fmt = (utc: boolean) =>
    new Intl.DateTimeFormat(intlLocale(), {
      hour: '2-digit',
      minute: '2-digit',
      ...(utc ? { timeZone: 'UTC' } : {}),
    }).format(at);
  return { utc: fmt(true), local: fmt(false) };
}

function weekdayName(day: number): string {
  // 2000-01-02 was a Sunday.
  return new Intl.DateTimeFormat(intlLocale(), { weekday: 'long', timeZone: 'UTC' }).format(
    new Date(Date.UTC(2000, 0, 2 + day)),
  );
}

function cronText(t: TFunction<'automation'>, c: CronSummary): string {
  switch (c.kind) {
    case 'everyMinute':
      return t('schedules.cronSummary.everyMinute');
    case 'everyMinutes':
      return t('schedules.cronSummary.everyMinutes', { count: c.count });
    case 'hourly':
      return t('schedules.cronSummary.hourly', { minute: String(c.minute).padStart(2, '0') });
    case 'everyHours':
      return t('schedules.cronSummary.everyHours', {
        count: c.count,
        minute: String(c.minute).padStart(2, '0'),
      });
    case 'daily': {
      const k = utcClock(c.hour, c.minute);
      return t('schedules.cronSummary.daily', { utc: k.utc, local: k.local });
    }
    case 'weekly': {
      const k = utcClock(c.hour, c.minute);
      return t('schedules.cronSummary.weekly', {
        day: weekdayName(c.weekday),
        utc: k.utc,
        local: k.local,
      });
    }
    case 'monthly': {
      const k = utcClock(c.hour, c.minute);
      return t('schedules.cronSummary.monthly', { day: c.day, utc: k.utc, local: k.local });
    }
  }
}

/** One schedule's frequency in words ("Every 6 hours", "Every day at 06:00 UTC"). */
function frequencyText(
  t: TFunction<'automation'>,
  tm: TFunction<'monitoring'>,
  schedule: Schedule['schedule'],
): { text: string; raw?: string } {
  if (schedule.interval_seconds) {
    const s = schedule.interval_seconds;
    return { text: s % 60 === 0 ? formatInterval(tm, s) : t('schedules.everySeconds', { seconds: s }) };
  }
  if (schedule.cron) {
    const c = summarizeCron(schedule.cron);
    return c
      ? { text: cronText(t, c), raw: schedule.cron }
      : { text: t('schedules.cronCustom', { cron: schedule.cron }), raw: schedule.cron };
  }
  return { text: '—' };
}

/** Sentence for a failed or skipped run; falls back to the server's text. */
function lastErrorText(t: TFunction<'automation'>, s: Schedule): string | null {
  if (!s.last_error && !s.last_error_code) return null;
  const code = s.last_error_code;
  if (code && t(`schedules.errors.${code}` as 'schedules.errors.schedule_run_failed', { defaultValue: '' })) {
    return t(`schedules.errors.${code}` as 'schedules.errors.schedule_run_failed', {
      ...(s.last_error_params ?? {}),
      defaultValue: '',
    });
  }
  return s.last_error;
}

type Notice = { tone: 'ok' | 'error'; text: string };

export function Schedules() {
  const { wsId } = useParams<{ wsId: string }>();
  const workspaceId = wsId ?? '';
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  const { t: tm } = useTranslation('monitoring');
  // Writes are admin-only on the API; stay optimistic while the role loads.
  const access = useWorkspaceAccess(workspaceId);
  const canManage = access.isLoading || access.isAdmin;
  const [notice, setNotice] = useState<Notice | null>(null);
  const [deleting, setDeleting] = useState<Schedule | null>(null);

  const list = useQuery({
    queryKey: ['workspaces', workspaceId, 'schedules'],
    queryFn: () => schedulesApi.list(workspaceId),
    enabled: !!workspaceId,
  });

  const items = list.data?.items ?? [];
  const kinds = new Set(items.map((s) => s.kind));
  const targetName = useTargetNames(workspaceId, kinds);
  const refresh = () => qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'schedules'] });
  const describe = (s: Schedule): string => {
    const name = s.kind === 'drift_check' ? t('schedules.thisWorkspace') : targetName(s.kind, s.target_id);
    return `${kindLabel(t, s.kind)}${name ? ` · ${name}` : ''}`;
  };

  const patch = useMutation({
    mutationFn: (vars: { s: Schedule; enabled: boolean }) =>
      schedulesApi.patch(vars.s.id, { enabled: vars.enabled }),
    onSuccess: (_d, vars) => {
      setNotice({
        tone: 'ok',
        text: t(vars.enabled ? 'schedules.notice.enabled' : 'schedules.notice.disabled', {
          name: describe(vars.s),
        }),
      });
      return refresh();
    },
    onError: (e) => setNotice({ tone: 'error', text: errorMessage(e) }),
  });

  const remove = useMutation({
    mutationFn: (s: Schedule) => schedulesApi.remove(s.id),
    onSuccess: (_d, s) => {
      setDeleting(null);
      setNotice({ tone: 'ok', text: t('schedules.notice.deleted', { name: describe(s) }) });
      return refresh();
    },
  });

  const runNow = useMutation({
    mutationFn: (s: Schedule) => schedulesApi.runNow(s.id),
    onSuccess: (res, s) => {
      const failed = res.last_status === 'error';
      setNotice({
        tone: failed ? 'error' : 'ok',
        text: t(failed ? 'schedules.notice.ranFailed' : 'schedules.notice.ran', {
          name: describe(s),
          reason: failed ? (lastErrorText(t, res) ?? '') : '',
        }),
      });
      return refresh();
    },
    onError: (e, s) =>
      setNotice({
        tone: 'error',
        text: t('schedules.notice.runError', { name: describe(s), error: errorMessage(e) }),
      }),
  });

  const [page, setPage] = useState(0);
  const zone = localZone();

  return (
    <div className="space-y-6">
      <SectionHeader title={t('schedules.title')} description={t('schedules.subtitle')} />

      <PredSchedulesList workspaceId={workspaceId} />

      <div role="status" aria-live="polite">
        {notice ? (
          <div
            className={`card flex items-start gap-2 text-sm ${
              notice.tone === 'error'
                ? 'text-danger-700 dark:text-danger-400'
                : 'text-ink-800 dark:text-ink-100'
            }`}
          >
            {notice.tone === 'error' ? (
              <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            ) : (
              <CircleCheck className="mt-0.5 h-4 w-4 shrink-0 text-success-600" aria-hidden />
            )}
            <span className="min-w-0 break-words">{notice.text}</span>
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 items-start gap-6 2xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        {canManage ? (
          <NewScheduleForm workspaceId={workspaceId} onCreated={(text) => setNotice({ tone: 'ok', text })} />
        ) : (
          <section className="card text-sm text-ink-600 dark:text-ink-300">
            {t('schedules.adminOnly')}
          </section>
        )}

        <section>
          <h2 className="h-section mb-1">{t('schedules.activeTitle')}</h2>
          <p className="hint mb-3">{t('schedules.timeNote', { zone })}</p>
          {list.isPending ? (
            <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
          ) : list.error ? (
            <div className="card flex flex-wrap items-center gap-3 text-sm text-danger-700 dark:text-danger-400">
              <span>{errorMessage(list.error)}</span>
              <button type="button" className="btn-secondary" onClick={() => list.refetch()}>
                {t('actions.retry', { ns: 'common' })}
              </button>
            </div>
          ) : items.length === 0 ? (
            <EmptyState icon={CalendarClock} title={t('schedules.emptyTitle')} description={t('schedules.empty')} />
          ) : (
            <div className="card overflow-hidden p-0">
              <div className="overflow-x-auto table-scroll">
                <table className="w-full text-sm">
                  <thead className="bg-white text-ink-500 dark:bg-ink-900">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.scheduleKind">{t('schedules.columns.kind')}</WithHelp></th>
                      <th className="px-4 py-2 text-left font-medium">{t('schedules.columns.target')}</th>
                      <th className="px-4 py-2 text-left font-medium"><WithHelp id="deploy.schedule">{t('schedules.columns.schedule')}</WithHelp></th>
                      <th className="px-4 py-2 text-left font-medium">{t('schedules.columns.lastRun')}</th>
                      <th className="px-4 py-2 text-center font-medium">{t('schedules.columns.enabled')}</th>
                      {canManage ? (
                        <th className="px-4 py-2 text-right font-medium">{t('schedules.columns.actions')}</th>
                      ) : null}
                    </tr>
                  </thead>
                  <tbody>
                    {paginate(items, clampPage(page, items.length)).map((s: Schedule) => {
                      const name =
                        s.kind === 'drift_check' ? t('schedules.thisWorkspace') : targetName(s.kind, s.target_id);
                      const freq = frequencyText(t, tm, s.schedule);
                      const why = lastErrorText(t, s);
                      const label = describe(s);
                      return (
                        <tr
                          key={s.id}
                          className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                        >
                          <td className="px-4 py-2">
                            <span className="pill-neutral">{kindLabel(t, s.kind)}</span>
                          </td>
                          <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                            {name === undefined ? (
                              <span className="text-ink-400">…</span>
                            ) : name === null ? (
                              <span className="text-ink-500">{t('schedules.targetMissing')}</span>
                            ) : (
                              name
                            )}
                          </td>
                          <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                            <span title={freq.raw}>{freq.text}</span>
                          </td>
                          <td className="px-4 py-2 text-xs">
                            {s.last_run_at ? (
                              <div className="space-y-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  {s.last_status === 'ok' || s.last_status === 'succeeded' ? (
                                    <StatusChip tone="success">{t('schedules.statusOk')}</StatusChip>
                                  ) : s.last_status === 'error' || s.last_status === 'failed' ? (
                                    <StatusChip tone="danger">{t('schedules.statusError')}</StatusChip>
                                  ) : s.last_status === 'skipped' ? (
                                    <StatusChip tone="warn">{t('schedules.statusSkipped')}</StatusChip>
                                  ) : (
                                    <span className="pill-neutral">
                                      {s.last_status ? t('schedules.statusOther') : '—'}
                                    </span>
                                  )}
                                  <span className="text-ink-500">{formatDateTime(s.last_run_at)}</span>
                                </div>
                                {why ? (
                                  <p
                                    className={`max-w-xs break-words ${
                                      s.last_status === 'error'
                                        ? 'text-danger-700 dark:text-danger-400'
                                        : 'text-ink-500 dark:text-ink-400'
                                    }`}
                                    title={s.last_error ?? undefined}
                                  >
                                    {why}
                                  </p>
                                ) : null}
                              </div>
                            ) : (
                              <span className="text-ink-500 dark:text-ink-400">{t('schedules.never')}</span>
                            )}
                          </td>
                          <td className="px-4 py-2 text-center">
                            <input
                              type="checkbox"
                              aria-label={t('schedules.toggleAria', { name: label })}
                              checked={s.enabled}
                              disabled={patch.isPending || !canManage}
                              onChange={(e) => patch.mutate({ s, enabled: e.target.checked })}
                            />
                          </td>
                          {canManage ? (
                            <td className="px-4 py-2 text-right text-xs">
                              <button
                                type="button"
                                className="text-accent-600 hover:underline disabled:opacity-50"
                                aria-label={t('schedules.runNowAria', { name: label })}
                                disabled={runNow.isPending}
                                onClick={() => runNow.mutate(s)}
                              >
                                {runNow.isPending && runNow.variables?.id === s.id
                                  ? t('schedules.running')
                                  : t('schedules.runNow')}
                              </button>
                              <span className="mx-1 text-ink-300">·</span>
                              <button
                                type="button"
                                className="text-danger-700 hover:underline dark:text-danger-400"
                                aria-label={t('schedules.deleteAria', { name: label })}
                                onClick={() => {
                                  remove.reset();
                                  setDeleting(s);
                                }}
                              >
                                {t('actions.delete', { ns: 'common' })}
                              </button>
                            </td>
                          ) : null}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          <Pagination
            page={clampPage(page, items.length)}
            total={items.length}
            onPage={setPage}
            className="mt-3"
          />
        </section>
      </div>

      <ConfirmDeleteDialog
        open={deleting !== null}
        title={t('schedules.deleteTitle')}
        body={deleting ? t('schedules.deleteConfirm', { name: describe(deleting) }) : null}
        confirmLabel={t('actions.delete', { ns: 'common' })}
        pendingLabel={t('schedules.deleting')}
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting)}
        onClose={() => setDeleting(null)}
      />
    </div>
  );
}

/** Kinds the form offers; `drift_monitor` is legacy (the Monitoring tab owns it) and `fairness_check` is set up in the model's Fairness tab (it needs the protected columns); both are listed, paused and run from here. */
const KIND_OPTIONS = [
  { value: 'retrain', hint: 'schedules.kinds.retrainHint' },
  { value: 'drift_check', hint: 'schedules.kinds.driftCheckHint' },
  { value: 'batch_predict', hint: 'schedules.kinds.batchPredictHint' },
  { value: 'dataset_refresh', hint: 'schedules.kinds.datasetRefreshHint' },
] as const satisfies readonly { value: ScheduleKind; hint: string }[];

const NO_TARGETS_REASON = {
  batch_predict: 'schedules.reason.noTargets_batch_predict',
  retrain: 'schedules.reason.noTargets_retrain',
  dataset_refresh: 'schedules.reason.noTargets_dataset_refresh',
  drift_check: 'schedules.reason.noTargets_drift_check',
} as const;

const TARGET_LABEL = {
  drift_monitor: 'schedules.targets.deployment',
  retrain: 'schedules.targets.experiment',
  drift_check: 'schedules.targets.workspace',
  batch_predict: 'schedules.targets.deployment',
  dataset_refresh: 'schedules.targets.dataSource',
  deployment_retrain: 'schedules.targets.deployment',
  fairness_check: 'schedules.targets.deployment',
  feature_materialize: 'schedules.targets.featureView',
  pipedag_run: 'schedules.targets.pipeline',
} as const satisfies Record<ScheduleKind, string>;

function NewScheduleForm({
  workspaceId,
  onCreated,
}: {
  workspaceId: string;
  onCreated: (message: string) => void;
}) {
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  const { t: td } = useTranslation('deploy');
  const [kind, setKind] = useState<ScheduleKind>('retrain');
  const [targetId, setTargetId] = useState<string>('');
  const [amount, setAmount] = useState<string>('1');
  const [unit, setUnit] = useState<IntervalUnit>('hours');
  // For batch_predict, the worker also needs ``input_data_source_id``
  // in the spec — surface a second picker.
  const [batchInputDsId, setBatchInputDsId] = useState<string>('');

  const deployments = useDeploymentOptions(workspaceId, kind === 'batch_predict');
  const dataSources = useDataSourceOptions(workspaceId, kind === 'dataset_refresh' || kind === 'batch_predict');
  const allExperiments = useExperimentOptions(workspaceId, kind === 'retrain');

  // For drift_check the target IS the workspace itself — auto-fill.
  const effectiveTargetId = kind === 'drift_check' ? workspaceId : targetId;
  const seconds = intervalToSeconds(Number(amount), unit);
  const validInterval =
    Number.isInteger(Number(amount)) && Number(amount) > 0 && seconds >= MIN_INTERVAL_SECONDS;

  const create = useMutation({
    mutationFn: () => {
      // Build the kind-specific spec.
      let spec: Record<string, unknown> | null = null;
      if (kind === 'retrain') {
        const exp = (allExperiments.data ?? []).find((e) => e.id === effectiveTargetId);
        spec = buildRetrainSpec({ data_source_id: exp?.data_source_id ?? null });
      } else if (kind === 'batch_predict' && batchInputDsId) {
        spec = { input_data_source_id: batchInputDsId };
      }
      return schedulesApi.create(workspaceId, {
        kind,
        target_id: effectiveTargetId,
        schedule: { interval_seconds: seconds },
        spec,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'schedules'] });
      setTargetId('');
      setBatchInputDsId('');
      onCreated(t('schedules.notice.created'));
    },
  });

  let targetOptions: { id: string; label: string }[] = [];
  if (kind === 'batch_predict') {
    targetOptions = (deployments.data ?? []).map((d) => ({
      id: d.id,
      label: `${d.endpoint_slug} (${statusLabel(td, d.status)})`,
    }));
  } else if (kind === 'retrain') {
    targetOptions = (allExperiments.data ?? []).map((e) => ({
      id: e.id,
      label: `${e.project_name} / ${e.name}`,
    }));
  } else if (kind === 'dataset_refresh') {
    targetOptions = (dataSources.data ?? []).map((d) => ({
      id: d.id,
      label: `${d.name} · ${d.kind}`,
    }));
  } else if (kind === 'drift_check') {
    // workspace itself — no picker needed.
    targetOptions = [{ id: workspaceId, label: t('schedules.thisWorkspace') }];
  }

  const kindHint = KIND_OPTIONS.find((o) => o.value === kind)?.hint;
  // Why Create is disabled, in words (the interval has its own hint).
  const targetsLoading = deployments.isPending || dataSources.isPending || allExperiments.isPending;
  const blockReason = !validInterval
    ? null
    : !effectiveTargetId
      ? targetOptions.length === 0 && !targetsLoading
        ? (NO_TARGETS_REASON[kind as keyof typeof NO_TARGETS_REASON] ?? 'schedules.reason.pickTarget')
        : ('schedules.reason.pickTarget' as const)
      : kind === 'batch_predict' && !batchInputDsId
        ? ('schedules.reason.pickInput' as const)
        : null;
  const canSubmit =
    !!effectiveTargetId &&
    validInterval &&
    !create.isPending &&
    (kind !== 'batch_predict' || !!batchInputDsId);

  return (
    <section className="card">
      <h2 className="mb-3 text-sm font-medium text-ink-900 dark:text-ink-50">{t('schedules.newTitle')}</h2>
      <div className="grid grid-cols-1 items-start gap-3 md:grid-cols-2">
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="kind">
            {t('schedules.kindLabel')}
          </label>
            <HelpTip id="deploy.scheduleKind" />
          </div>
          <select
            id="kind"
            className="input"
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as ScheduleKind);
              setTargetId('');
              setBatchInputDsId('');
            }}
          >
            {KIND_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {kindLabel(t, o.value)}
              </option>
            ))}
          </select>
          <p className="hint mt-1">{kindHint ? t(kindHint) : null}</p>
        </div>
        <div>
          <label className="field" htmlFor="target">
            {t(TARGET_LABEL[kind])}
          </label>
          <select
            id="target"
            className="input"
            value={kind === 'drift_check' ? workspaceId : targetId}
            disabled={kind === 'drift_check'}
            onChange={(e) => setTargetId(e.target.value)}
          >
            <option value="">—</option>
            {targetOptions.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        <div className="md:col-span-2">
          <span className="field" id="interval-label">
            {t('schedules.intervalLabel')}
          </span>
          <div className="flex items-center gap-2" role="group" aria-labelledby="interval-label">
            <span className="text-sm text-ink-600 dark:text-ink-300">{t('schedules.every')}</span>
            <input
              id="interval"
              className="input w-24"
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              aria-label={t('schedules.intervalAmountAria')}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
            <select
              className="input w-auto"
              aria-label={t('schedules.intervalUnitAria')}
              value={unit}
              onChange={(e) => setUnit(e.target.value as IntervalUnit)}
            >
              {INTERVAL_UNITS.map((u) => (
                <option key={u} value={u}>
                  {t(`schedules.units.${u}`, { count: Math.max(1, Number(amount) || 1) })}
                </option>
              ))}
            </select>
          </div>
          <p className="hint mt-1">
            {validInterval ? t('schedules.utcNote', { zone: localZone() }) : t('schedules.intervalInvalid')}
          </p>
        </div>
      </div>

      {kind === 'batch_predict' && (
        <div className="mt-3">
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="batch-input">
            {t('schedules.inputSourceLabel')}
          </label>
            <HelpTip id="deploy.schSource" />
          </div>
          <select
            id="batch-input"
            className="input md:max-w-md"
            value={batchInputDsId}
            onChange={(e) => setBatchInputDsId(e.target.value)}
          >
            <option value="">—</option>
            {(dataSources.data ?? []).map((d) => (
              <option key={d.id} value={d.id}>
                {d.name} · {d.kind}
              </option>
            ))}
          </select>
          <p className="hint mt-1">{t('schedules.inputSourceHint')}</p>
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button className="btn-primary" disabled={!canSubmit} onClick={() => create.mutate()}>
          {create.isPending ? t('schedules.submitting') : t('schedules.submit')}
        </button>
        {create.error && <ErrorBanner error={create.error} />}
        {!canSubmit && !create.isPending && blockReason && (
          <p className="hint" data-testid="schedule-block-reason">
            {t(blockReason)}
          </p>
        )}
      </div>
    </section>
  );
}
