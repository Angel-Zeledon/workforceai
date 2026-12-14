/**
 * Settings > Scheduled reports: a governed metric or a saved question rendered on a
 * timetable and mailed (HTML table + CSV) and/or sent to a webhook, or a threshold
 * alert that only speaks when the number breaches a condition.
 */
import { useEffect, useMemo, useState } from 'react';
import type { FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { BellRing, CalendarClock, History, Pause, Pencil, Play, Plus, Send, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import { askDataApi, dashboardsApi, dataSourcesApi, deploymentsApi, queriesApi, reportsApi } from '@/api/endpoints';
import { HEALTH_MEASURES } from '@/api/predSinkTypes';
import type { ReportPreview, ReportRunInfo, ReportSchedule } from '@/api/endpoints';
import { metricsApi } from '@/api/metrics';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { refreshErrorSentence } from '@/components/featstore/featstoreUi';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatNumber } from '@/i18n/format';
import {
  ALERT_OPS,
  FREQUENCIES,
  describeAlert,
  describeTimetable,
  emptyForm,
  formProblem,
  formToAlert,
  formToBody,
  formToSource,
  scheduleToForm,
  weekdayName,
} from '@/pages/scheduledReports.helpers';
import type { ReportForm } from '@/pages/scheduledReports.helpers';

type Translate = (key: string, options?: Record<string, unknown>) => string;

const INPUT =
  'w-full rounded-md border border-ink-300 bg-white px-3 py-1.5 text-[13.5px] dark:border-ink-600 dark:bg-ink-900';

function runError(r: ReportRunInfo): string | null {
  if (!r.error_code) return r.error;
  return refreshErrorSentence(r.error_code, r.error_params) ?? r.error_code;
}

function Preview({ data }: { data: ReportPreview }) {
  const { t } = useTranslation('settings');
  return (
    <div className="space-y-1 rounded-md border border-ink-200 p-3 text-[12.5px] dark:border-ink-700" role="status">
      <p className="font-medium text-ink-800 dark:text-ink-100">
        {data.value !== null
          ? t('scheduledReports.previewValue', {
              label: data.value_label ?? '',
              value: formatNumber(data.value),
            })
          : t('scheduledReports.previewRows', { count: data.row_count })}
      </p>
      {data.alert_breached_now !== null ? (
        <p className="text-ink-600 dark:text-ink-300">
          {data.alert_breached_now ? t('scheduledReports.breachedNow') : t('scheduledReports.notBreachedNow')}
        </p>
      ) : null}
      {data.definition ? (
        <p className="text-ink-500">{t('scheduledReports.definition', { name: data.definition })}</p>
      ) : null}
      <table className="w-full text-left">
        <thead>
          <tr>
            {data.columns.map((c) => (
              <th key={c} className="pr-3 font-medium text-ink-500">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.slice(0, 5).map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className="pr-3">
                  {String(cell ?? '')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface EditorProps {
  open: boolean;
  wsId: string;
  editing: ReportSchedule | null;
  onClose: () => void;
  onSaved: () => void;
}

export function ScheduledReportEditor({ open, wsId, editing, onClose, onSaved }: EditorProps) {
  const { t, i18n } = useTranslation('settings');
  const tx = t as unknown as Translate;
  const { t: tpRaw } = useTranslation('predsink');
  const tp = tpRaw as unknown as Translate;
  const lang = i18n.language.startsWith('es') ? 'es' : 'en';
  const [f, setF] = useState<ReportForm>(() => emptyForm(lang));
  const [preview, setPreview] = useState<ReportPreview | null>(null);
  useEffect(() => {
    if (open) {
      setF(editing ? scheduleToForm(editing) : emptyForm(lang));
      setPreview(null);
    }
  }, [open, editing, lang]);
  const set = (patch: Partial<ReportForm>) => {
    setPreview(null);
    setF((s) => ({ ...s, ...patch }));
  };

  const deployments = useQuery({
    queryKey: ['deployments', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: open && f.kind === 'deployment_kpi',
  });
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open,
  });
  const recipients = useQuery({
    queryKey: ['report-recipients', wsId],
    queryFn: () => reportsApi.recipients(wsId),
    enabled: open,
  });
  const metrics = useQuery({
    queryKey: ['metrics-approved', wsId, f.dataSourceId],
    queryFn: () => metricsApi.list(wsId, f.dataSourceId),
    enabled: open && f.kind === 'metric' && !!f.dataSourceId,
  });
  const turns = useQuery({
    queryKey: ['ask-turns', f.dataSourceId],
    queryFn: () => askDataApi.turns(f.dataSourceId),
    enabled: open && f.kind === 'query_plan' && !!f.dataSourceId && !editing,
  });
  const savedQueries = useQuery({
    queryKey: ['saved-queries', wsId],
    queryFn: () => queriesApi.saved.list(wsId),
    enabled: open && f.kind === 'saved_query',
  });
  const dashboards = useQuery({
    queryKey: ['dashboards', wsId],
    queryFn: () => dashboardsApi.list(wsId),
    enabled: open && f.kind === 'dashboard',
  });
  const approved = (metrics.data?.items ?? []).filter((m) => m.status === 'approved');
  const questions = (turns.data ?? []).filter((x) => x.plan && !x.error_code);

  const save = useMutation({
    mutationFn: () => (editing ? reportsApi.update(editing.id, formToBody(f)) : reportsApi.create(wsId, formToBody(f))),
    onSuccess: onSaved,
  });
  const dry = useMutation({
    mutationFn: () => reportsApi.preview(wsId, formToSource(f), f.mode === 'alert' ? formToAlert(f) : null),
    onSuccess: setPreview,
  });
  const problem = formProblem(f);
  const maxRecipients = recipients.data?.max ?? 10;
  const toggleUser = (id: string) =>
    set({
      userIds: f.userIds.includes(id) ? f.userIds.filter((x) => x !== id) : [...f.userIds, id],
    });
  const canPreview =
    f.kind === 'saved_query'
      ? !!f.queryId
      : f.kind === 'dashboard'
        ? !!f.dashboardId
        : f.kind === 'deployment_kpi'
          ? !!f.deploymentId
          : !!f.dataSourceId && (f.kind === 'metric' ? !!f.metric : !!f.turnId || !!f.plan);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!problem) save.mutate();
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={editing ? t('scheduledReports.editTitle', { name: editing.name }) : t('scheduledReports.newTitle')}
    >
      <form onSubmit={submit} className="space-y-4" aria-label={t('scheduledReports.formAria')}>
        <div>
          <HelpLabel htmlFor="rep-name" help="data.reportName">
            {t('scheduledReports.name')}
          </HelpLabel>
          <input
            id="rep-name"
            value={f.name}
            onChange={(e) => set({ name: e.target.value })}
            maxLength={120}
            className={INPUT}
          />
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <HelpLabel htmlFor="rep-kind" help="data.reportKind">
              {t('scheduledReports.what')}
            </HelpLabel>
            <Select
              id="rep-kind"
              value={f.kind}
              disabled={!!editing}
              onChange={(v) =>
                set({
                  kind: v as ReportForm['kind'],
                  metric: '',
                  turnId: '',
                  queryId: '',
                  dashboardId: '',
                  plan: null,
                })
              }
              options={[
                { value: 'metric', label: t('scheduledReports.kindMetric') },
                {
                  value: 'query_plan',
                  label: t('scheduledReports.kindQuestion'),
                },
                { value: 'saved_query', label: t('scheduledReports.kindSavedQuery') },
                { value: 'dashboard', label: t('scheduledReports.kindDashboard') },
                { value: 'deployment_kpi', label: t('scheduledReports.kindDeployment') },
              ]}
            />
          </div>
          {f.kind === 'saved_query' ? (
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-query" help="data.reportSavedQuery">
                {t('scheduledReports.savedQuery')}
              </HelpLabel>
              <Select
                id="rep-query"
                value={f.queryId}
                disabled={!!editing}
                onChange={(v) => set({ queryId: v })}
                options={[
                  { value: '', label: t('scheduledReports.choose') },
                  ...(savedQueries.data?.items ?? []).map((q) => ({ value: q.id, label: q.name })),
                ]}
              />
              {savedQueries.isSuccess && savedQueries.data.items.length === 0 ? (
                <p className="text-[12px] text-ink-500">{t('scheduledReports.noSavedQueries')}</p>
              ) : null}
            </div>
          ) : f.kind === 'dashboard' ? (
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-dashboard" help="data.reportDashboard">
                {t('scheduledReports.dashboard')}
              </HelpLabel>
              <Select
                id="rep-dashboard"
                value={f.dashboardId}
                disabled={!!editing}
                onChange={(v) => set({ dashboardId: v })}
                options={[
                  { value: '', label: t('scheduledReports.choose') },
                  ...(dashboards.data?.items ?? []).map((d) => ({ value: d.id, label: d.name })),
                ]}
              />
              {dashboards.isSuccess && dashboards.data.items.length === 0 ? (
                <p className="text-[12px] text-ink-500">{t('scheduledReports.noDashboards')}</p>
              ) : null}
            </div>
          ) : f.kind === 'deployment_kpi' ? (
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-dep" help="deploy.predKpiDeployment">
                {t('scheduledReports.deployment')}
              </HelpLabel>
              <Select
                id="rep-dep"
                value={f.deploymentId}
                disabled={!!editing}
                onChange={(v) => set({ deploymentId: v })}
                options={[
                  { value: '', label: t('scheduledReports.choose') },
                  ...(deployments.data ?? []).map((d) => ({ value: d.id, label: d.endpoint_slug })),
                ]}
              />
            </div>
          ) : (
          <div className="space-y-1">
            <HelpLabel htmlFor="rep-ds" help="data.reportDataSource">
              {t('scheduledReports.dataSource')}
            </HelpLabel>
            <Select
              id="rep-ds"
              value={f.dataSourceId}
              disabled={!!editing}
              onChange={(v) => set({ dataSourceId: v, metric: '', turnId: '', plan: null })}
              options={[
                { value: '', label: t('scheduledReports.choose') },
                ...(sources.data ?? []).map((s) => ({
                  value: s.id,
                  label: s.name,
                })),
              ]}
            />
          </div>
          )}
        </div>

        {f.kind === 'saved_query' || f.kind === 'dashboard' ? null : f.kind === 'deployment_kpi' ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-measure" help="deploy.predKpiMeasure">
                {t('scheduledReports.deploymentMeasure')}
              </HelpLabel>
              <Select
                id="rep-measure"
                value={f.measure}
                onChange={(v) => set({ measure: v })}
                options={HEALTH_MEASURES.map((m) => ({ value: m, label: tp(`measure.${m}`) }))}
              />
            </div>
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-kpi-days" help="deploy.predKpiDays">
                {t('scheduledReports.deploymentDays')}
              </HelpLabel>
              <input
                id="rep-kpi-days"
                inputMode="numeric"
                value={f.kpiDays}
                onChange={(e) => set({ kpiDays: e.target.value })}
                className={INPUT}
              />
            </div>
          </div>
        ) : f.kind === 'metric' ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-metric" help="data.reportMetric">
                {t('scheduledReports.metric')}
              </HelpLabel>
              <Select
                id="rep-metric"
                value={f.metric}
                disabled={!!editing}
                onChange={(v) => set({ metric: v })}
                options={[
                  { value: '', label: t('scheduledReports.choose') },
                  ...approved.map((m) => ({ value: m.slug, label: m.name })),
                ]}
              />
              {f.dataSourceId && metrics.isSuccess && approved.length === 0 ? (
                <p className="text-[12px] text-ink-500">{t('scheduledReports.noApproved')}</p>
              ) : null}
            </div>
            <div className="">
              <HelpLabel htmlFor="rep-group" help="data.reportGroupBy">
                {t('scheduledReports.groupBy')}
              </HelpLabel>
              <input
                id="rep-group"
                value={f.groupBy}
                onChange={(e) => set({ groupBy: e.target.value })}
                placeholder={t('scheduledReports.groupByPlaceholder')}
                disabled={!!editing}
                className={INPUT}
              />
            </div>
          </div>
        ) : editing ? (
          <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('scheduledReports.questionKept')}</p>
        ) : (
          <div className="space-y-1">
            <HelpLabel htmlFor="rep-question" help="data.reportQuestion">
              {t('scheduledReports.question')}
            </HelpLabel>
            <Select
              id="rep-question"
              value={f.turnId}
              onChange={(v) => set({ turnId: v })}
              options={[
                { value: '', label: t('scheduledReports.choose') },
                ...questions.map((q) => ({
                  value: q.id,
                  label:
                    q.question ??
                    t('scheduledReports.builderQuestion', {
                      date: formatDateTime(q.created_at),
                    }),
                })),
              ]}
            />
            {f.dataSourceId && turns.isSuccess && questions.length === 0 ? (
              <p className="text-[12px] text-ink-500">{t('scheduledReports.noQuestions')}</p>
            ) : null}
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <HelpLabel htmlFor="rep-mode" help="data.reportMode">
              {t('scheduledReports.mode')}
            </HelpLabel>
            <Select
              id="rep-mode"
              value={f.mode}
              onChange={(v) => set({ mode: v as ReportForm['mode'] })}
              options={[
                { value: 'report', label: t('scheduledReports.modeReport') },
                { value: 'alert', label: t('scheduledReports.modeAlert') },
              ]}
            />
          </div>
          <div className="space-y-1">
            <HelpLabel htmlFor="rep-lang" help="data.reportLanguage">
              {t('scheduledReports.language')}
            </HelpLabel>
            <Select
              id="rep-lang"
              value={f.language}
              onChange={(v) => set({ language: v as 'en' | 'es' })}
              options={[
                { value: 'en', label: 'English' },
                { value: 'es', label: 'Español' },
              ]}
            />
          </div>
        </div>

        {f.mode === 'alert' ? (
          <fieldset className="grid gap-3 rounded-md border border-ink-200 p-3 sm:grid-cols-3 dark:border-ink-700">
            <legend className="px-1 text-[12px] text-ink-500">{t('scheduledReports.alertLegend')}</legend>
            <div className="space-y-1">
              <HelpLabel htmlFor="rep-op" help="data.reportCondition">
                {t('scheduledReports.condition')}
              </HelpLabel>
              <Select
                id="rep-op"
                value={f.alertOp}
                onChange={(v) => set({ alertOp: v as ReportForm['alertOp'] })}
                options={ALERT_OPS.map((op) => ({
                  value: op,
                  label: tx(`scheduledReports.ops.${op}`),
                }))}
              />
            </div>
            <div className="">
              <HelpLabel htmlFor="rep-threshold" help="data.reportThreshold">
                {t('scheduledReports.threshold')}
              </HelpLabel>
              <input
                id="rep-threshold"
                inputMode="decimal"
                value={f.alertValue}
                onChange={(e) => set({ alertValue: e.target.value })}
                className={INPUT}
              />
            </div>
            <div className="">
              <HelpLabel htmlFor="rep-cooldown" help="data.reportCooldown">
                {t('scheduledReports.cooldown')}
              </HelpLabel>
              <input
                id="rep-cooldown"
                inputMode="numeric"
                value={f.cooldown}
                onChange={(e) => set({ cooldown: e.target.value })}
                className={INPUT}
              />
            </div>
          </fieldset>
        ) : null}

        <fieldset className="grid gap-3 rounded-md border border-ink-200 p-3 sm:grid-cols-3 dark:border-ink-700">
          <legend className="px-1 text-[12px] text-ink-500">{t('scheduledReports.scheduleLegend')}</legend>
          <div className="space-y-1">
            <HelpLabel htmlFor="rep-freq" help="data.reportFrequency">
              {t('scheduledReports.frequency')}
            </HelpLabel>
            <Select
              id="rep-freq"
              value={f.frequency}
              onChange={(v) => set({ frequency: v as ReportForm['frequency'] })}
              options={FREQUENCIES.map((x) => ({
                value: x,
                label: tx(`scheduledReports.freq.${x}`),
              }))}
            />
          </div>
          {f.frequency === 'interval' ? (
            <div className="">
              <HelpLabel htmlFor="rep-every" help="data.reportInterval">
                {t('scheduledReports.everyMinutes')}
              </HelpLabel>
              <input
                id="rep-every"
                inputMode="numeric"
                value={f.everyMinutes}
                onChange={(e) => set({ everyMinutes: e.target.value })}
                className={INPUT}
              />
            </div>
          ) : (
            <>
              {f.frequency === 'weekly' ? (
                <div className="space-y-1">
                  <HelpLabel htmlFor="rep-weekday" help="data.reportWeekday">
                    {t('scheduledReports.weekday')}
                  </HelpLabel>
                  <Select
                    id="rep-weekday"
                    value={f.weekday}
                    onChange={(v) => set({ weekday: v })}
                    options={[0, 1, 2, 3, 4, 5, 6].map((d) => ({
                      value: String(d),
                      label: weekdayName(d, lang),
                    }))}
                  />
                </div>
              ) : null}
              {f.frequency === 'monthly' ? (
                <div className="">
                  <HelpLabel htmlFor="rep-day" help="data.reportDayOfMonth">
                    {t('scheduledReports.dayOfMonth')}
                  </HelpLabel>
                  <input
                    id="rep-day"
                    inputMode="numeric"
                    value={f.day}
                    onChange={(e) => set({ day: e.target.value })}
                    className={INPUT}
                  />
                </div>
              ) : null}
              <div className="">
                <HelpLabel htmlFor="rep-hour" help="data.reportHour">
                  {t('scheduledReports.hour')}
                </HelpLabel>
                <input
                  id="rep-hour"
                  inputMode="numeric"
                  value={f.hour}
                  onChange={(e) => set({ hour: e.target.value })}
                  className={INPUT}
                />
              </div>
              <div className="">
                <HelpLabel htmlFor="rep-minute" help="data.reportMinute">
                  {t('scheduledReports.minute')}
                </HelpLabel>
                <input
                  id="rep-minute"
                  inputMode="numeric"
                  value={f.minute}
                  onChange={(e) => set({ minute: e.target.value })}
                  className={INPUT}
                />
              </div>
            </>
          )}
          <div className="sm:col-span-3">
            <HelpLabel htmlFor="rep-tz" help="data.reportTimezone">
              {t('scheduledReports.timezone')}
            </HelpLabel>
            <input
              id="rep-tz"
              value={f.timezone}
              onChange={(e) => set({ timezone: e.target.value })}
              className={INPUT}
            />
          </div>
        </fieldset>

        <fieldset className="space-y-2 rounded-md border border-ink-200 p-3 dark:border-ink-700">
          <legend className="inline-flex items-center gap-1 px-1 text-[12px] text-ink-500">
            {t('scheduledReports.deliveryLegend')} <HelpTip id="data.reportDelivery" />
          </legend>
          <p className="inline-flex items-center gap-1 text-[12px] text-ink-500">
            {t('scheduledReports.recipientsHint', { max: maxRecipients })} <HelpTip id="data.reportRecipients" />
          </p>
          <ul className="grid gap-1 sm:grid-cols-2" aria-label={t('scheduledReports.recipientsAria')}>
            {(recipients.data?.items ?? []).map((u) => (
              <li key={u.id}>
                <label className="flex items-center gap-2 text-[13px]">
                  <input
                    type="checkbox"
                    checked={f.userIds.includes(u.id)}
                    disabled={!f.userIds.includes(u.id) && f.userIds.length >= maxRecipients}
                    onChange={() => toggleUser(u.id)}
                  />
                  <span>
                    {u.name} <span className="text-ink-500">{u.email}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="flex items-center gap-1">
            <label className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" checked={f.webhook} onChange={(e) => set({ webhook: e.target.checked })} />
              {t('scheduledReports.webhook')}
            </label>
            <HelpTip id="data.reportWebhook" />
          </div>
        </fieldset>

        {preview ? <Preview data={preview} /> : null}
        {dry.isError ? (
          <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
            {errorMessage(dry.error)}
          </p>
        ) : null}
        {save.isError ? (
          <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
            {errorMessage(save.error)}
          </p>
        ) : null}
        {problem ? <p className="text-[12px] text-ink-500">{tx(`scheduledReports.problems.${problem}`)}</p> : null}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('scheduledReports.cancel')}</Button>
          <Button disabled={!canPreview || dry.isPending} onClick={() => dry.mutate()}>
            {dry.isPending ? t('scheduledReports.previewing') : t('scheduledReports.preview')}
          </Button>
          <Button type="submit" variant="primary" disabled={!!problem || save.isPending}>
            {save.isPending ? t('scheduledReports.saving') : t('scheduledReports.save')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function Runs({ id }: { id: string }) {
  const { t } = useTranslation('settings');
  const q = useQuery({
    queryKey: ['report-runs', id],
    queryFn: () => reportsApi.runs(id),
  });
  if (!q.data) return <p className="text-[12px] text-ink-500">{t('scheduledReports.loading')}</p>;
  if (q.data.length === 0) return <p className="text-[12px] text-ink-500">{t('scheduledReports.noRuns')}</p>;
  return (
    <table className="w-full text-left text-[12.5px]" aria-label={t('scheduledReports.historyAria')}>
      <thead className="text-ink-500">
        <tr>
          <th className="pr-3 font-medium">
            <span className="inline-flex items-center gap-1">
              {t('scheduledReports.col.when')} <HelpTip id="data.reportColWhen" />
            </span>
          </th>
          <th className="pr-3 font-medium">
            <span className="inline-flex items-center gap-1">
              {t('scheduledReports.col.status')} <HelpTip id="data.reportColStatus" />
            </span>
          </th>
          <th className="pr-3 font-medium">
            <span className="inline-flex items-center gap-1">
              {t('scheduledReports.col.rows')} <HelpTip id="data.reportColRows" />
            </span>
          </th>
          <th className="pr-3 font-medium">
            <span className="inline-flex items-center gap-1">
              {t('scheduledReports.col.value')} <HelpTip id="data.reportColValue" />
            </span>
          </th>
          <th className="pr-3 font-medium">
            <span className="inline-flex items-center gap-1">
              {t('scheduledReports.col.deliveredTo')} <HelpTip id="data.reportColDelivered" />
            </span>
          </th>
          <th className="font-medium">
            <span className="inline-flex items-center gap-1">
              {t('scheduledReports.col.error')} <HelpTip id="data.reportColError" />
            </span>
          </th>
        </tr>
      </thead>
      <tbody>
        {q.data.map((r) => (
          <tr key={r.id} className="border-t border-ink-100 align-top dark:border-ink-800">
            <td className="py-1 pr-3">
              {r.created_at ? formatDateTime(r.created_at) : ''}
              <span className="ml-1 text-ink-500">({t(`scheduledReports.trigger.${r.trigger}`)})</span>
            </td>
            <td className="pr-3">
              <span
                className={
                  r.status === 'succeeded' ? 'pill-success' : r.status === 'failed' ? 'pill-danger' : 'pill-neutral'
                }
              >
                {t(`scheduledReports.runStatus.${r.status}`)}
              </span>
              {r.alert_fired ? <span className="pill-warn ml-1">{t('scheduledReports.alertFired')}</span> : null}
            </td>
            <td className="pr-3">{r.rows ?? ''}</td>
            <td className="pr-3">{r.value !== null ? formatNumber(r.value) : ''}</td>
            <td className="pr-3">
              {[
                ...(r.delivered_to.email ?? []),
                ...(r.delivered_to.webhook ? [t('scheduledReports.webhookShort')] : []),
              ].join(', ') || t('scheduledReports.nobody')}
            </td>
            <td>{runError(r) ?? ''}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ReportCard({
  s,
  canWrite,
  onEdit,
  onDelete,
  onChanged,
}: {
  s: ReportSchedule;
  canWrite: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onChanged: () => void;
}) {
  const { t, i18n } = useTranslation('settings');
  const tx = t as unknown as Translate;
  const { t: tpRaw } = useTranslation('predsink');
  const tp = tpRaw as unknown as Translate;
  const [showRuns, setShowRuns] = useState(false);
  const send = useMutation({
    mutationFn: () => reportsApi.sendNow(s.id),
    onSuccess: onChanged,
  });
  const toggle = useMutation({
    mutationFn: () => (s.enabled ? reportsApi.pause(s.id) : reportsApi.resume(s.id)),
    onSuccess: onChanged,
  });
  const failing = s.enabled && s.consecutive_failures > 0;
  const subject =
    (s.source_info.kind === 'saved_query' || s.source_info.kind === 'dashboard') && s.source_info.name
      ? s.source_info.name
      : s.source.kind === 'deployment_kpi'
      ? tx('scheduledReports.subjectDeployment', { measure: tp(`measure.${s.source.measure}`) })
      : s.source_info.kind === 'metric'
      ? t('scheduledReports.subjectMetric', {
          metric: s.source_info.metric ?? '',
          source: s.source_info.data_source_name ?? '',
        })
      : t('scheduledReports.subjectQuestion', {
          source: s.source_info.data_source_name ?? '',
        });
  return (
    <Card className="space-y-2 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{s.name}</h3>
        <span className={s.mode === 'alert' ? 'pill-warn' : 'pill-accent'}>
          {tx(`scheduledReports.mode_${s.mode}`)}
        </span>
        <HelpTip id="data.reportAlert" />
        {!s.enabled ? (
          <span className="pill-neutral">{t('scheduledReports.paused')}</span>
        ) : failing ? (
          <span className="pill-danger">{t('scheduledReports.failing')}</span>
        ) : (
          <span className="pill-success">{t('scheduledReports.active')}</span>
        )}
        <HelpTip id="data.reportStatus" />
        {s.mode === 'alert' && s.alert_state.breached ? (
          <>
            <span className="pill-danger">{t('scheduledReports.breached')}</span>
            <HelpTip id="data.reportBreached" />
          </>
        ) : null}
      </div>
      <p className="text-[13px] text-ink-700 dark:text-ink-200">{subject}</p>
      <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
        {describeTimetable(s.timetable, tx, i18n.language)} · {s.timezone}
        {s.alert ? ` — ${describeAlert(s.alert, tx)}` : ''}
      </p>
      <p className="text-[12px] text-ink-500 dark:text-ink-400">
        {s.next_run_at
          ? t('scheduledReports.nextRun', {
              date: formatDateTime(s.next_run_at),
            })
          : ''}
        {s.last_run_at
          ? ` · ${t('scheduledReports.lastRun', { date: formatDateTime(s.last_run_at), status: tx(`scheduledReports.runStatus.${s.last_status ?? 'running'}`) })}`
          : ` · ${t('scheduledReports.neverRun')}`}
      </p>
      {s.last_run?.status === 'failed' ? (
        <p role="status" className="text-[12.5px] text-red-600 dark:text-red-400">
          {runError(s.last_run)}
        </p>
      ) : null}
      {send.isError ? (
        <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
          {errorMessage(send.error)}
        </p>
      ) : null}
      {send.isSuccess ? (
        <p role="status" className="text-[12.5px] text-emerald-700 dark:text-emerald-400">
          {send.data.status === 'succeeded' ? t('scheduledReports.sentOk') : (runError(send.data) ?? '')}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {canWrite ? (
          <>
            <Button icon={Send} disabled={send.isPending} onClick={() => send.mutate()}>
              {send.isPending ? t('scheduledReports.sending') : t('scheduledReports.sendNow')}
            </Button>
            <Button icon={s.enabled ? Pause : Play} disabled={toggle.isPending} onClick={() => toggle.mutate()}>
              {s.enabled ? t('scheduledReports.pause') : t('scheduledReports.resume')}
            </Button>
            <Button icon={Pencil} onClick={onEdit}>
              {t('scheduledReports.edit')}
            </Button>
          </>
        ) : null}
        <Button icon={History} aria-expanded={showRuns} onClick={() => setShowRuns(!showRuns)}>
          {t('scheduledReports.history')}
        </Button>
        {canWrite ? (
          <Button variant="ghost" icon={Trash2} onClick={onDelete}>
            {t('scheduledReports.remove')}
          </Button>
        ) : null}
      </div>
      {showRuns ? (
        <div className="border-t border-ink-200 pt-2 dark:border-ink-700">
          <Runs id={s.id} />
        </div>
      ) : null}
    </Card>
  );
}

export function ScheduledReports() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ['reports', wsId],
    queryFn: () => reportsApi.list(wsId),
    enabled: !!wsId,
  });
  const [editor, setEditor] = useState<{
    open: boolean;
    editing: ReportSchedule | null;
  }>({ open: false, editing: null });
  const [toRemove, setToRemove] = useState<ReportSchedule | null>(null);
  const refresh = () =>
    qc
      .invalidateQueries({ queryKey: ['reports', wsId] })
      .then(() => qc.invalidateQueries({ queryKey: ['report-runs'] }));
  const remove = useMutation({
    mutationFn: (id: string) => reportsApi.remove(id),
    onSuccess: () => {
      setToRemove(null);
      void refresh();
    },
  });
  const items = useMemo(() => list.data?.items ?? [], [list.data]);
  // Deep link from search / lineage (`?schedule=<id>`): open that report's editor once.
  const [search] = useSearchParams();
  const deepSchedule = search.get('schedule');
  const [deepDone, setDeepDone] = useState<string | null>(null);
  useEffect(() => {
    if (!deepSchedule || deepDone === deepSchedule || !list.isSuccess) return;
    setDeepDone(deepSchedule);
    const hit = items.find((s) => s.id === deepSchedule);
    if (hit) setEditor({ open: true, editing: hit });
  }, [deepSchedule, deepDone, list.isSuccess, items]);
  const canWrite = list.data?.can_write ?? false;
  const limits = list.data?.limits;
  const full = limits?.max_schedules != null && items.length >= limits.max_schedules;

  return (
    <div className="space-y-5">
      <SectionHeader
        title={t('scheduledReports.title')}
        description={t('scheduledReports.subtitle')}
        help={<HelpTip id="data.scheduledReport" />}
        action={
          canWrite ? (
            <Button
              variant="primary"
              icon={Plus}
              disabled={full}
              onClick={() => setEditor({ open: true, editing: null })}
            >
              {t('scheduledReports.new')}
            </Button>
          ) : undefined
        }
      />
      {limits ? (
        <p className="inline-flex items-center gap-1 text-[12px] text-ink-500 dark:text-ink-400">
          {t('scheduledReports.limits', {
            schedules: items.length,
            maxSchedules: limits.max_schedules ?? t('scheduledReports.noLimit'),
            runs: limits.runs_today,
            maxRuns: limits.max_runs_per_day ?? t('scheduledReports.noLimit'),
          })}{' '}
          <HelpTip id="data.reportLimits" />
        </p>
      ) : null}
      {list.isError ? (
        <p role="alert" className="text-[13px] text-red-600 dark:text-red-400">
          {errorMessage(list.error)}
        </p>
      ) : null}
      {list.isSuccess && items.length === 0 ? (
        <EmptyState
          icon={CalendarClock}
          title={t('scheduledReports.emptyTitle')}
          description={t('scheduledReports.emptyBody')}
          action={
            canWrite
              ? {
                  label: t('scheduledReports.new'),
                  icon: BellRing,
                  onClick: () => setEditor({ open: true, editing: null }),
                }
              : undefined
          }
        />
      ) : (
        <ul className="space-y-3" aria-label={t('scheduledReports.listAria')}>
          {items.map((s) => (
            <li key={s.id}>
              <ReportCard
                s={s}
                canWrite={canWrite}
                onEdit={() => setEditor({ open: true, editing: s })}
                onDelete={() => setToRemove(s)}
                onChanged={() => void refresh()}
              />
            </li>
          ))}
        </ul>
      )}
      <ScheduledReportEditor
        open={editor.open}
        wsId={wsId}
        editing={editor.editing}
        onClose={() => setEditor({ open: false, editing: null })}
        onSaved={() => {
          setEditor({ open: false, editing: null });
          void refresh();
        }}
      />
      <ConfirmDialog
        open={toRemove !== null}
        title={t('scheduledReports.removeTitle')}
        body={t('scheduledReports.removeBody', { name: toRemove?.name ?? '' })}
        confirmLabel={t('scheduledReports.remove')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toRemove && remove.mutate(toRemove.id)}
        onClose={() => setToRemove(null)}
      />
    </div>
  );
}
