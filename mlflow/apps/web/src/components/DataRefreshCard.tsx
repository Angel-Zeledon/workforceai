/**
 * "Keep this data up to date": the refresh state of one data source.
 *
 * Shows when it was last refreshed / checked and when it runs next, lets a workspace
 * admin pick hourly / daily / weekly (or off) and what should start when new data
 * arrives (guarded retrain, re-run pipelines, drift check), lists the version history
 * with its column changes, offers "Use this version" for a version held back because
 * its columns changed, and links the pipelines and deployments that use the data.
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { autoRefreshApi } from '@/api/endpoints';
import type { AutoRefreshBody, AutoRefreshState, SchemaChange } from '@/api/types';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type Frequency = 'off' | 'hourly' | 'daily' | 'weekly';
const KEEP_CHOICES = [1, 3, 5, 10, 20];
const HOURS = Array.from({ length: 24 }, (_, h) => h);

const MAX_SLA_HOURS = 8760;

/** The freshness limit typed in the box: '' = no limit, a whole number 1..8760, or invalid. */
// eslint-disable-next-line react-refresh/only-export-components
export function parseSla(text: string): { value: number | null; valid: boolean } {
  const v = text.trim();
  if (!v) return { value: null, valid: true };
  if (!/^\d+$/.test(v)) return { value: null, valid: false };
  const n = Number(v);
  return n >= 1 && n <= MAX_SLA_HOURS ? { value: n, valid: true } : { value: null, valid: false };
}

/** Whole hours since a timestamp (never negative); null when there is none. */
// eslint-disable-next-line react-refresh/only-export-components
export function ageHours(iso: string | null, now: number = Date.now()): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : Math.max(0, Math.floor((now - t) / 3_600_000));
}

/** One sentence per column change ("Removed city", "city is now town", ...). */
export function SchemaChangeList({ changes }: { changes: SchemaChange[] }) {
  const { t } = useTranslation('data');
  const kindOf = (v: string | undefined) =>
    v ? t(`refresh.types.${v}`, { defaultValue: v }) : '';
  return (
    <ul className="space-y-0.5 text-xs" data-testid="schema-changes">
      {changes.map((c, i) => (
        <li
          key={`${c.kind}-${c.column}-${i}`}
          className={
            c.kind === 'added'
              ? 'text-ink-600 dark:text-ink-300'
              : 'text-amber-700 dark:text-amber-300'
          }
        >
          <span data-i18n-ignore>
            {t(`refresh.change.${c.kind}`, {
              column: c.column,
              to: c.to_column ?? kindOf(c.to),
              from: kindOf(c.from),
            })}
          </span>
        </li>
      ))}
    </ul>
  );
}

function initialFrequency(state: AutoRefreshState): Frequency {
  const f = state.schedule?.frequency;
  if (!state.schedule?.enabled) return 'off';
  return f === 'hourly' || f === 'daily' || f === 'weekly' ? f : 'daily';
}

export function DataRefreshCard({
  wsId,
  dataSourceId,
}: {
  wsId: string;
  dataSourceId: string;
}) {
  const { t, i18n } = useTranslation('data');
  const { t: tSettings } = useTranslation('settings');
  const { t: tErrors } = useTranslation('errors');
  const qc = useQueryClient();
  const { isAdmin, canWrite } = useWorkspaceAccess(wsId);
  const state = useQuery({
    queryKey: ['auto-refresh', dataSourceId],
    queryFn: () => autoRefreshApi.get(dataSourceId),
    enabled: !!dataSourceId,
  });

  const [frequency, setFrequency] = useState<Frequency>('off');
  const [hour, setHour] = useState(3);
  const [weekday, setWeekday] = useState(0);
  const [keep, setKeep] = useState(5);
  const [policy, setPolicy] = useState<'pause' | 'accept'>('pause');
  const [notify, setNotify] = useState(true);
  const [drift, setDrift] = useState(false);
  const [retrain, setRetrain] = useState<string[]>([]);
  const [rerun, setRerun] = useState<string[]>([]);
  const [sla, setSla] = useState('');
  const [saved, setSaved] = useState(false);

  // Start the form from what the server has (and again after a save).
  const data = state.data;
  useEffect(() => {
    if (!data) return;
    setFrequency(initialFrequency(data));
    setHour(data.schedule?.hour ?? 3);
    setWeekday(data.schedule?.weekday ?? 0);
    setKeep(data.settings.keep);
    setPolicy(data.settings.schema_policy);
    setNotify(data.settings.notify);
    setSla(data.settings.freshness_sla_hours ? String(data.settings.freshness_sla_hours) : '');
    setDrift(data.settings.on_change.drift_check);
    setRetrain(data.settings.on_change.retrain_deployment_ids);
    setRerun(data.settings.on_change.rerun_pipeline_ids);
  }, [data]);

  const save = useMutation({
    mutationFn: () => {
      const body: AutoRefreshBody = {
        frequency,
        keep,
        schema_policy: policy,
        notify,
        on_change: {
          retrain_deployment_ids: retrain,
          rerun_pipeline_ids: rerun,
          drift_check: drift,
        },
      };
      // Only sent when changed, so saving a schedule never touches a limit set elsewhere.
      const typed = parseSla(sla);
      if (typed.valid && typed.value !== (data?.settings.freshness_sla_hours ?? null)) {
        body.freshness_sla_hours = typed.value;
      }
      if (frequency === 'daily' || frequency === 'weekly') body.hour = hour;
      if (frequency === 'weekly') body.weekday = weekday;
      return autoRefreshApi.put(dataSourceId, body);
    },
    onSuccess: (next) => {
      qc.setQueryData(['auto-refresh', dataSourceId], next);
      setSaved(true);
    },
  });
  const accept = useMutation({
    mutationFn: (datasetId: string) => autoRefreshApi.accept(dataSourceId, datasetId),
    onSuccess: (next) => {
      qc.setQueryData(['auto-refresh', dataSourceId], next);
      void qc.invalidateQueries({ queryKey: ['datasets', 'for-source', dataSourceId] });
      void qc.invalidateQueries({ queryKey: ['data-source', dataSourceId] });
    },
  });

  const toggle = (list: string[], id: string, on: boolean) =>
    on ? [...list, id] : list.filter((x) => x !== id);

  const header = <WithHelp id="data.autoRefresh">{t('refresh.title')}</WithHelp>;
  if (state.isLoading) {
    return (
      <Card header={header}>
        <p className="text-sm text-ink-500">{t('datasets.versionsLoading')}</p>
      </Card>
    );
  }
  if (state.error || !data) {
    return (
      <Card header={header}>
        <p role="alert" className="text-sm text-red-600 dark:text-red-400">
          {errorMessage(state.error)}
        </p>
      </Card>
    );
  }

  const failing = data.last_status === 'error';
  const never = t('refresh.never');
  const code = data.last_error_code;
  const errorText = !code
    ? null
    : i18n.exists(`settings:connections.testError.${code}`)
      ? tSettings(`connections.testError.${code}` as 'connections.testError.unknown')
      : i18n.exists(`data:refresh.reasons.${code}`)
        ? t(`refresh.reasons.${code}` as 'refresh.reasons.source_empty')
        : i18n.exists(`errors:codes.${code}`)
          ? tErrors(`codes.${code}` as 'status.default')
          : code;
  const limit = data.settings.freshness_sla_hours ?? null;
  const age = ageHours(data.last_refreshed_at);
  const stale = limit !== null && age !== null && age >= limit;
  const slaCheck = parseSla(sla);
  const linkedAny = data.linked.pipelines.length > 0 || data.linked.deployments.length > 0;
  const edit = isAdmin && data.refreshable;

  return (
    <Card header={header}>
      <div className="space-y-4">
        <p className="text-xs text-ink-500">{t('refresh.subtitle')}</p>

        {data.held && (
          <div
            role="alert"
            className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200"
          >
            <p className="flex items-center gap-1.5 font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />
              <WithHelp id="data.heldVersion">{t('refresh.held.title')}</WithHelp>
            </p>
            <p className="mt-1 text-xs">{t('refresh.held.body')}</p>
            <div className="mt-2">
              <SchemaChangeList changes={data.held.schema_changes} />
            </div>
            {canWrite && (
              <div className="mt-2">
                <Button
                  variant="secondary"
                  disabled={accept.isPending}
                  onClick={() => accept.mutate((data.held as { id: string }).id)}
                >
                  {accept.isPending ? t('refresh.held.accepting') : t('refresh.held.accept')}
                </Button>
                {accept.error && <ErrorBanner error={accept.error} className="mt-1" />}
              </div>
            )}
          </div>
        )}

        <div
          className="space-y-1 rounded-lg border border-ink-200 px-3 py-2 text-sm dark:border-ink-700"
          data-testid="freshness-status"
        >
          <p className="flex flex-wrap items-center gap-2">
            <WithHelp id="bidata.freshnessStatus">
              {age === null
                ? t('refresh.freshness.neverRefreshed')
                : limit
                  ? t('refresh.freshness.line', {
                      when: formatDateTime(data.last_refreshed_at as string),
                      age: formatInteger(age),
                      limit: formatInteger(limit),
                    })
                  : t('refresh.freshness.lineNoLimit', {
                      when: formatDateTime(data.last_refreshed_at as string),
                      age: formatInteger(age),
                    })}
            </WithHelp>
            {stale && <span className="pill-warn">{t('refresh.freshness.stale')}</span>}
          </p>
          {failing && (
            <p className="flex items-start gap-1.5 text-red-600 dark:text-red-400">
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <span>{t('refresh.freshness.failed', { code: code ?? 'unknown' })}</span>
            </p>
          )}
          <p className="text-xs text-ink-500">
            <WithHelp id="bidata.staleAlerts">{t('refresh.freshness.notifies')}</WithHelp>
          </p>
        </div>

        <dl className="grid grid-cols-1 gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs text-ink-500">{t('refresh.lastRefreshed')}</dt>
            <dd>{data.last_refreshed_at ? formatDateTime(data.last_refreshed_at) : never}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500">{t('refresh.lastChecked')}</dt>
            <dd>{data.last_checked_at ? formatDateTime(data.last_checked_at) : never}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500">{t('refresh.nextRefresh')}</dt>
            <dd>
              {data.schedule?.next_run_at
                ? formatDateTime(data.schedule.next_run_at)
                : t('refresh.notScheduled')}
            </dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500">{t('refresh.statusLabel')}</dt>
            <dd>
              {data.last_status === null ? (
                '—'
              ) : failing ? (
                <span className="inline-flex items-start gap-1.5 text-red-600 dark:text-red-400">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
                  <span>
                    {t('refresh.statusError', { n: formatInteger(data.failures_in_a_row) })}
                    {errorText ? ` · ${errorText}` : ''}
                  </span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 className="h-4 w-4" aria-hidden />
                  {t('refresh.statusOk')}
                </span>
              )}
            </dd>
          </div>
        </dl>

        {!data.refreshable ? (
          <p className="rounded-lg bg-ink-50 px-3 py-2 text-xs text-ink-600 dark:bg-ink-800 dark:text-ink-300">
            {t('refresh.notRefreshable')}
          </p>
        ) : (
          <fieldset disabled={!edit} className="space-y-4 disabled:opacity-80">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <div className="flex items-center gap-1">
                  <label className="field" htmlFor="refresh-frequency">
                  {t('refresh.frequency')}
                </label>
                  <HelpTip id="data.autoRefresh" />
                </div>
                <Select
                  id="refresh-frequency"
                  value={frequency}
                  onChange={(v) => setFrequency(v as Frequency)}
                  options={(['off', 'hourly', 'daily', 'weekly'] as const).map((f) => ({
                    value: f,
                    label: t(`refresh.freq.${f}`),
                  }))}
                />
              </div>
              {frequency === 'weekly' && (
                <div>
                  <div className="flex items-center gap-1">
                    <label className="field" htmlFor="refresh-weekday">
                    {t('refresh.weekday')}
                  </label>
                    <HelpTip id="deploy.schWeekday" />
                  </div>
                  <Select
                    id="refresh-weekday"
                    value={String(weekday)}
                    onChange={(v) => setWeekday(Number(v))}
                    options={(t('refresh.weekdays', { returnObjects: true }) as string[]).map(
                      (label, i) => ({ value: String(i), label }),
                    )}
                  />
                </div>
              )}
              {(frequency === 'daily' || frequency === 'weekly') && (
                <div>
                  <div className="flex items-center gap-1">
                    <label className="field" htmlFor="refresh-hour">
                    {t('refresh.hour')}
                  </label>
                    <HelpTip id="deploy.schHour" />
                  </div>
                  <Select
                    id="refresh-hour"
                    value={String(hour)}
                    onChange={(v) => setHour(Number(v))}
                    options={HOURS.map((h) => ({
                      value: String(h),
                      label: `${String(h).padStart(2, '0')}:00`,
                    }))}
                  />
                </div>
              )}
              <div>
                <div className="flex items-center gap-1">
                  <label className="field" htmlFor="refresh-keep">
                  {t('refresh.keep')}
                </label>
                  <HelpTip id="data.rfKeep" />
                </div>
                <Select
                  id="refresh-keep"
                  value={String(keep)}
                  onChange={(v) => setKeep(Number(v))}
                  options={KEEP_CHOICES.map((k) => ({ value: String(k), label: String(k) }))}
                />
              </div>
            </div>
            <p className="text-xs text-ink-500">{t('refresh.keepHint')}</p>

            <div className="max-w-xs">
              <div className="flex items-center gap-1">
                <label className="field" htmlFor="refresh-sla">
                  {t('refresh.freshness.label')}
                </label>
                <HelpTip id="bidata.freshnessLimit" />
              </div>
              <input
                id="refresh-sla"
                className="input w-full"
                inputMode="numeric"
                placeholder={t('refresh.freshness.placeholder')}
                value={sla}
                aria-invalid={!slaCheck.valid}
                aria-describedby="refresh-sla-hint"
                onChange={(e) => setSla(e.target.value)}
              />
              <p
                id="refresh-sla-hint"
                className={`mt-1 text-xs ${slaCheck.valid ? 'text-ink-500' : 'text-red-600 dark:text-red-400'}`}
              >
                {slaCheck.valid ? t('refresh.freshness.hint') : t('refresh.freshness.invalid')}
              </p>
            </div>

            <div className="space-y-2">
              <h3 className="field">{t('refresh.whenChanges')}</h3>
              {!linkedAny && <p className="text-xs text-ink-500">{t('refresh.noneLinked')}</p>}
              {data.linked.deployments.map((d) => {
                const hint = `refresh-needs-${d.id}`;
                return (
                  <div className="flex items-center gap-1">
                    <label key={d.id} className="flex items-start gap-2 text-sm">
                    <Checkbox
                      checked={retrain.includes(d.id)}
                      disabled={!d.has_retrain_schedule}
                      aria-describedby={d.has_retrain_schedule ? undefined : hint}
                      aria-label={`${t('refresh.retrainDeployments')} ${d.slug}`}
                      onChange={(on) => setRetrain(toggle(retrain, d.id, on))}
                      className="mt-0.5"
                    />
                    <span>
                      <span data-i18n-ignore className="font-medium">
                        {d.slug}
                      </span>{' '}
                      <span className="text-ink-600 dark:text-ink-300">
                        {t('refresh.retrainDeployments')}
                      </span>
                      {!d.has_retrain_schedule && (
                        <span id={hint} className="block text-xs text-ink-500">
                          {t('refresh.needsRetrainSchedule')}
                        </span>
                      )}
                    </span>
                  </label>
                    <HelpTip id="data.rfRetrain" />
                  </div>
                );
              })}
              {data.linked.pipelines.map((p) => (
                <div className="flex items-center gap-1">
                  <label key={p.id} className="flex items-start gap-2 text-sm">
                  <Checkbox
                    checked={rerun.includes(p.id)}
                    aria-label={`${t('refresh.rerunPipelines')} ${p.name}`}
                    onChange={(on) => setRerun(toggle(rerun, p.id, on))}
                    className="mt-0.5"
                  />
                  <span>
                    <span data-i18n-ignore className="font-medium">
                      {p.name}
                    </span>{' '}
                    <span className="text-ink-600 dark:text-ink-300">
                      {t('refresh.rerunPipelines')}
                    </span>
                  </span>
                </label>
                  <HelpTip id="data.rfRerun" />
                </div>
              ))}
              {data.linked.deployments.length > 0 && (
                <div className="flex items-center gap-1">
                  <label className="flex items-start gap-2 text-sm">
                  <Checkbox
                    checked={drift}
                    aria-label={t('refresh.driftCheck')}
                    onChange={setDrift}
                    className="mt-0.5"
                  />
                  <span>{t('refresh.driftCheck')}</span>
                </label>
                  <HelpTip id="data.rfDrift" />
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              <h3 className="field">
                <WithHelp id="data.schemaChanges">{t('refresh.schemaPolicy')}</WithHelp>
              </h3>
              {(['pause', 'accept'] as const).map((p) => (
                <label key={p} className="flex items-center gap-2 text-sm">
                  <input
                    type="radio"
                    name="refresh-policy"
                    checked={policy === p}
                    onChange={() => setPolicy(p)}
                  />
                  {t(`refresh.policy.${p}`)}
                </label>
              ))}
            </div>

            <div className="flex items-center gap-1">
              <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={notify} onChange={setNotify} aria-label={t('refresh.notify')} />
              {t('refresh.notify')}
            </label>
              <HelpTip id="data.rfNotify" />
            </div>

            {edit && (
              <div className="flex flex-wrap items-center gap-3">
                <Button
                  variant="primary"
                  disabled={save.isPending || !slaCheck.valid}
                  onClick={() => {
                    setSaved(false);
                    save.mutate();
                  }}
                >
                  {save.isPending ? t('refresh.saving') : t('refresh.save')}
                </Button>
                {saved && !save.isPending && !save.error && (
                  <span role="status" className="text-sm text-emerald-700 dark:text-emerald-400">
                    {t('refresh.saved')}
                  </span>
                )}
                {save.error && (
                  <span role="alert" className="error">
                    {t('refresh.saveError', { error: errorMessage(save.error) })}
                  </span>
                )}
              </div>
            )}
          </fieldset>
        )}

        <div>
          <h3 className="field">{t('refresh.history')}</h3>
          {data.history.length === 0 ? (
            <p className="text-xs text-ink-500">{t('refresh.historyEmpty')}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="text-ink-500">
                  <tr>
                    <th className="px-2 py-1 text-left font-medium">{t('refresh.colVersion')}</th>
                    <th className="px-2 py-1 text-left font-medium">{t('refresh.colWhen')}</th>
                    <th className="px-2 py-1 text-left font-medium">{t('refresh.colRows')}</th>
                    <th className="px-2 py-1 text-left font-medium">{t('refresh.colHow')}</th>
                    <th className="px-2 py-1 text-left font-medium">
                      <WithHelp id="data.schemaChanges">{t('refresh.colChanges')}</WithHelp>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.history.map((h) => (
                    <tr key={h.id} className="border-t border-ink-200 align-top dark:border-ink-800">
                      <td className="px-2 py-1 font-medium">
                        {t('datasets.versionLabel', { version: h.version })}
                        {h.status === 'held' && (
                          <span className="pill-warn ml-1.5">{t('datasets.statusHeld')}</span>
                        )}
                      </td>
                      <td className="px-2 py-1">
                        {h.created_at ? formatDateTime(h.created_at) : t('datasets.dateUnknown')}
                      </td>
                      <td className="px-2 py-1">
                        {h.row_count != null ? formatInteger(h.row_count) : '—'}
                      </td>
                      <td className="px-2 py-1">
                        {h.trigger ? t(`refresh.trigger.${h.trigger}`, { defaultValue: h.trigger }) : '—'}
                      </td>
                      <td className="px-2 py-1">
                        {h.schema_changes.length > 0 ? (
                          <SchemaChangeList changes={h.schema_changes} />
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div>
          <h3 className="field">{t('refresh.linked')}</h3>
          {!linkedAny ? (
            <p className="text-xs text-ink-500">{t('refresh.linkedNone')}</p>
          ) : (
            <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <div>
                <p className="text-xs text-ink-500">{t('refresh.linkedPipelines')}</p>
                <ul className="space-y-0.5">
                  {data.linked.pipelines.map((p) => (
                    <li key={p.id} data-i18n-ignore>
                      {p.project_id ? (
                        <Link
                          className="link"
                          to={`/workspaces/${wsId}/projects/${p.project_id}/pipeline-studio/${p.id}`}
                        >
                          {p.name}
                        </Link>
                      ) : (
                        p.name
                      )}
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <p className="text-xs text-ink-500">{t('refresh.linkedDeployments')}</p>
                <ul className="space-y-0.5">
                  {data.linked.deployments.map((d) => (
                    <li key={d.id} data-i18n-ignore>
                      <Link className="link" to={`/deployments/${d.id}`}>
                        {d.slug}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}
