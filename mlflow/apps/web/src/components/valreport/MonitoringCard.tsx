/** Schedule of a deployment's ongoing-monitoring report (monthly / quarterly) and "make one now". */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CalendarClock, Play } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { currentLanguage } from '@/i18n';
import { formatDate } from '@/i18n/format';
import { JobProgress } from './JobProgress';
import { useReportJob } from './useReportJob';
import { valreportApi } from './valreportApi';
import type { MonitoringSettings, ReportJob, ReportOptions } from './valreportTypes';

type Form = Omit<MonitoringSettings, 'last_run_at' | 'last_status' | 'schedule_id'>;

export function MonitoringCard({
  deploymentId,
  canAdmin,
  options,
  listKey,
  job,
}: {
  deploymentId: string;
  canAdmin: boolean;
  options: ReportOptions | null;
  listKey: unknown[];
  job: ReportJob | null;
}) {
  const { t } = useTranslation('valreport');
  const qc = useQueryClient();
  const key = ['valreport', 'monitoring', deploymentId];
  const settings = useQuery({ queryKey: key, queryFn: () => valreportApi.monitoring(deploymentId), retry: false });
  const [form, setForm] = useState<Form | null>(null);

  useEffect(() => {
    const d = settings.data;
    if (!d) return;
    setForm({
      // A deployment without a schedule yet starts with "run on a schedule" ticked.
      enabled: d.schedule_id ? d.enabled : true,
      cadence: d.cadence,
      source: d.source,
      data_source_id: d.data_source_id,
      target_column: d.target_column,
      decision_column: d.decision_column,
      positive_class: d.positive_class,
      lookback_days: d.lookback_days,
      notify: d.notify,
      thresholds: d.thresholds,
    });
  }, [settings.data]);

  const save = useMutation({
    mutationFn: (body: Form) => valreportApi.saveMonitoring(deploymentId, body),
    onSuccess: (next) => {
      qc.setQueryData(key, next);
      void qc.invalidateQueries({ queryKey: listKey });
    },
  });
  const computing = useReportJob(job, () => {
    void qc.invalidateQueries({ queryKey: listKey });
    void qc.invalidateQueries({ queryKey: key });
  });
  const runNow = useMutation({
    mutationFn: () => valreportApi.runMonitoring(deploymentId, currentLanguage()),
    onSuccess: (next) => computing.start(next),
  });

  if (settings.error) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {errorMessage(settings.error)}
      </p>
    );
  }
  const s = settings.data;
  if (!s || !form) return null;
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));
  const disabled = !canAdmin || save.isPending;
  const needsSource = form.source === 'data_source' && !form.data_source_id;

  return (
    <Card
      header={
        <>
          <CalendarClock className="h-4 w-4 text-ink-500" aria-hidden />
          {t('monitoring.title')} <HelpTip id="valreport.monitoring" />
        </>
      }
    >
      <p className="mb-3 max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('monitoring.lead')}</p>
      <div className="grid gap-3 text-[13px] md:grid-cols-2">
        <label className="inline-flex items-center gap-2">
          <Checkbox
            checked={form.enabled}
            disabled={disabled}
            onChange={(on) => set('enabled', on)}
            aria-label={t('monitoring.enabled')}
          />
          {t('monitoring.enabled')}
        </label>
        <label className="inline-flex items-center gap-2">
          <Checkbox
            checked={form.notify}
            disabled={disabled}
            onChange={(on) => set('notify', on)}
            aria-label={t('monitoring.notify')}
          />
          {t('monitoring.notify')}
        </label>
        <HelpLabel help="deploy.checkFrequency" label=<span className="mb-1 block font-medium">{t('monitoring.cadence')}</span> className="block">
          <select
            className="input w-full"
            disabled={disabled}
            value={form.cadence}
            onChange={(e) => set('cadence', e.target.value === 'quarterly' ? 'quarterly' : 'monthly')}
          >
            <option value="monthly">{t('monitoring.monthly')}</option>
            <option value="quarterly">{t('monitoring.quarterly')}</option>
          </select>
        </HelpLabel>
        <HelpLabel help="deploy.vrSource" label=<span className="mb-1 block font-medium">{t('monitoring.source')}</span> className="block">
          <select
            className="input w-full"
            disabled={disabled}
            value={form.source}
            onChange={(e) => set('source', e.target.value === 'data_source' ? 'data_source' : 'outcomes')}
          >
            <option value="outcomes">{t('monitoring.sourceOutcomes')}</option>
            <option value="data_source">{t('monitoring.sourceData')}</option>
          </select>
        </HelpLabel>
        {form.source === 'outcomes' ? (
          <HelpLabel help="deploy.vrLookback" label=<span className="mb-1 block font-medium">{t('monitoring.lookback')}</span> className="block">
            <input
              type="number"
              min={30}
              max={1095}
              className="input w-full"
              disabled={disabled}
              value={form.lookback_days}
              onChange={(e) => set('lookback_days', Math.min(1095, Math.max(30, Number(e.target.value) || 365)))}
            />
          </HelpLabel>
        ) : (
          <>
            <HelpLabel help="deploy.vrDataSource" label=<span className="mb-1 block font-medium">{t('monitoring.dataSource')}</span> className="block">
              <select
                className="input w-full"
                disabled={disabled}
                value={form.data_source_id ?? ''}
                onChange={(e) => set('data_source_id', e.target.value || null)}
              >
                <option value="">{t('monitoring.pick')}</option>
                {(options?.data_sources ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </HelpLabel>
            <HelpLabel help="deploy.vrTarget" label=<span className="mb-1 block font-medium">{t('monitoring.target')}</span> className="block">
              <input
                className="input w-full"
                disabled={disabled}
                maxLength={200}
                placeholder={options?.target}
                value={form.target_column ?? ''}
                onChange={(e) => set('target_column', e.target.value || null)}
              />
            </HelpLabel>
            <HelpLabel help="valreport.override" label={<span className="mb-1 flex items-center gap-1 font-medium">
                {t('monitoring.decision')} 
              </span>} className="block">
<input
                className="input w-full"
                disabled={disabled}
                maxLength={200}
                value={form.decision_column ?? ''}
                onChange={(e) => set('decision_column', e.target.value || null)}
              />
</HelpLabel>
          </>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {canAdmin ? (
          <>
            <Button variant="primary" disabled={disabled || needsSource} onClick={() => save.mutate(form)}>
              {save.isPending ? t('saving') : t('monitoring.save')}
            </Button>
            <Button
              disabled={runNow.isPending || computing.active || !options?.supported}
              onClick={() => runNow.mutate()}
            >
              <Play className="h-3.5 w-3.5" aria-hidden />
              {runNow.isPending || computing.active ? t('running') : t('monitoring.runNow')}
            </Button>
          </>
        ) : (
          <p className="text-xs text-ink-500 dark:text-ink-400">{t('monitoring.adminOnly')}</p>
        )}
        <span className="ml-auto text-xs text-ink-500 dark:text-ink-400">
          {s.last_run_at
            ? t('monitoring.lastRun', { date: formatDate(s.last_run_at), status: s.last_status ?? '-' })
            : t('monitoring.never')}
        </span>
      </div>
      <JobProgress
        job={computing.job}
        canCancel={canAdmin}
        cancelling={computing.cancel.isPending}
        onCancel={() => computing.cancel.mutate()}
      />
      {(save.error ?? runNow.error ?? computing.cancel.error) ? (
        <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">
          {errorMessage(save.error ?? runNow.error ?? computing.cancel.error)}
        </p>
      ) : null}
    </Card>
  );
}
