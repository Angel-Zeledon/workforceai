/**
 * Guarded scheduled retraining for an in-house deployment: the schedule
 * (frequency, primary metric, promotion margin) and the decision log that
 * records every promoted / kept / failed / skipped retrain with its numbers.
 */

import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, ArrowRight, History, Play, RotateCw, Save } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { retrainApi, schedulesApi } from '@/api/endpoints';
import type { RetrainDecision, RetrainDecisionStatus, RetrainSettings } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Pagination } from '@/components/ui/Pagination';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { DEFAULT_PAGE_SIZE, clampPage } from '@/components/ui/paginate';
import {
  RETRAIN_FREQUENCIES,
  formatDateTime,
  formatMargin,
  formatMetric,
  frequencyOptions,
  frequencyToBody,
  frequencyValue,
} from './monitoring.helpers';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'text-[12px] font-medium text-ink-600 dark:text-ink-300';

export function RetrainingPanel({ deploymentId }: { deploymentId: string }) {
  const settings = useQuery({
    queryKey: ['retrain-settings', deploymentId],
    queryFn: () => retrainApi.settings(deploymentId),
    enabled: !!deploymentId,
  });
  return (
    <div className="space-y-4">
      {settings.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(settings.error)}
        </p>
      )}
      {settings.isLoading && (
        <p className="text-[13px] text-ink-500">Loading retraining settings...</p>
      )}
      {settings.data && (
        <ScheduleCard
          key={settings.data.schedule_id ?? 'new'}
          deploymentId={deploymentId}
          settings={settings.data}
        />
      )}
      <DecisionLog deploymentId={deploymentId} />
    </div>
  );
}

function ScheduleCard({
  deploymentId,
  settings,
}: {
  deploymentId: string;
  settings: RetrainSettings;
}) {
  const qc = useQueryClient();
  const [enabled, setEnabled] = useState(settings.schedule_id ? settings.enabled : true);
  const [frequency, setFrequency] = useState(
    frequencyValue(settings.interval_seconds, settings.cron, RETRAIN_FREQUENCIES[1].value),
  );
  const [metric, setMetric] = useState(settings.primary_metric ?? '');
  const [marginType, setMarginType] = useState<'absolute' | 'relative'>(settings.margin_type);
  const [margin, setMargin] = useState(
    settings.margin_type === 'relative'
      ? String(+(settings.margin * 100).toFixed(4))
      : String(settings.margin),
  );
  const [timeoutHours, setTimeoutHours] = useState(String(settings.timeout_hours));
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmRun, setConfirmRun] = useState(false);

  const metricNames = Object.keys(settings.current_metrics);
  const autoLabel = settings.primary_metric
    ? 'Automatic'
    : `Automatic${settings.effective_primary_metric ? ` (${settings.effective_primary_metric})` : ''}`;
  const metricOptions = [
    { value: '', label: autoLabel },
    ...metricNames.map((m) => ({ value: m, label: m })),
  ];
  if (metric && !metricNames.includes(metric)) metricOptions.push({ value: metric, label: metric });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['retrain-settings', deploymentId] });
    void qc.invalidateQueries({ queryKey: ['retrain-decisions', deploymentId] });
  };

  const save = useMutation({
    mutationFn: () => {
      const raw = Number(margin.trim() || '0');
      if (!Number.isFinite(raw) || raw < 0) throw new Error('The margin must be 0 or more.');
      if (marginType === 'relative' && raw > 100) {
        throw new Error('A relative margin must be 100% or less.');
      }
      const timeout = Number(timeoutHours.trim());
      if (!Number.isFinite(timeout) || timeout <= 0) {
        throw new Error('The timeout must be a number of hours above 0.');
      }
      return retrainApi.saveSettings(deploymentId, {
        enabled,
        pipeline_spec_id: settings.pipeline_spec_id,
        primary_metric: metric || null,
        margin: marginType === 'relative' ? raw / 100 : raw,
        margin_type: marginType,
        timeout_hours: timeout,
        ...frequencyToBody(frequency),
      });
    },
    onMutate: () => setFormError(null),
    onSuccess: (data) => {
      qc.setQueryData(['retrain-settings', deploymentId], data);
      refresh();
    },
    onError: (err) => setFormError(errorMessage(err)),
  });

  const runNow = useMutation({
    mutationFn: () => schedulesApi.runNow(settings.schedule_id!),
    onSuccess: () => {
      setConfirmRun(false);
      refresh();
    },
  });

  const recipe = settings.resolved_pipeline_spec;
  const dataset = settings.resolved_dataset;
  const canRun = !!settings.schedule_id && settings.enabled && settings.problems.length === 0;

  return (
    <Card
      header={
        <>
          <RotateCw className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span>Scheduled retraining</span>
          <InfoTooltip label="About scheduled retraining">
            On each run the deployed model&apos;s pipeline is retrained on the latest version of
            its dataset. The best new model replaces the deployed one only if it beats it on the
            primary metric by at least the margin; error metrics such as RMSE or MAE count lower
            as better. A promotion creates a new pipeline version, so the previous one stays
            available under Versions for rollback. Every decision is logged below.
          </InfoTooltip>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2.5 text-[13px] text-ink-800 dark:text-ink-100">
            <Switch checked={enabled} onChange={setEnabled} aria-label="Scheduled retraining" />
            Retrain on a schedule
          </label>
          <span className="text-[12px] text-ink-500">
            {settings.last_run_at
              ? `Last run ${formatDateTime(settings.last_run_at)}`
              : 'Not run yet'}
          </span>
        </div>

        <dl className="grid gap-2 rounded-lg bg-ink-50 px-3 py-2.5 text-[12px] dark:bg-ink-800/60 sm:grid-cols-2">
          <div>
            <dt className="text-ink-500">Deployed model</dt>
            <dd className="font-medium text-ink-900 dark:text-ink-50">
              {settings.current_pipeline
                ? `${settings.current_pipeline.name} v${settings.current_pipeline.version}`
                : '-'}
            </dd>
          </div>
          <div>
            <dt className="text-ink-500">Retrains with</dt>
            <dd className="font-medium text-ink-900 dark:text-ink-50">
              {recipe ? `${recipe.name} v${recipe.version}` : '-'}
              {dataset ? ` on dataset version ${dataset.version}` : ''}
            </dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="text-ink-500">Current metrics</dt>
            <dd className="font-mono tabular-nums text-ink-800 dark:text-ink-100">
              {metricNames.length
                ? metricNames
                    .map((m) => `${m} ${formatMetric(settings.current_metrics[m])}`)
                    .join(' · ')
                : 'None recorded'}
            </dd>
          </div>
        </dl>

        {settings.problems.length > 0 && (
          <ul className="space-y-1 rounded-lg bg-amber-50 px-3 py-2 text-[12px] text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
            {settings.problems.map((p) => (
              <li key={p} className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                {p}
              </li>
            ))}
          </ul>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <label className={LABEL}>
            Frequency
            <Select
              className="mt-1"
              aria-label="Retrain frequency"
              options={frequencyOptions(RETRAIN_FREQUENCIES, settings.interval_seconds, settings.cron)}
              value={frequency}
              onChange={setFrequency}
              disabled={!enabled}
            />
          </label>
          <label className={LABEL}>
            Primary metric
            <Select
              className="mt-1"
              aria-label="Primary metric"
              options={metricOptions}
              value={metric}
              onChange={setMetric}
            />
          </label>
          <label className={LABEL}>
            Required improvement
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="decimal"
              aria-label="Required improvement"
              value={margin}
              onChange={(e) => setMargin(e.target.value)}
            />
          </label>
          <label className={LABEL}>
            Margin type
            <Select
              className="mt-1"
              aria-label="Margin type"
              options={[
                { value: 'absolute', label: 'Absolute (metric units)' },
                { value: 'relative', label: 'Relative (% of current)' },
              ]}
              value={marginType}
              onChange={(v) => setMarginType(v as 'absolute' | 'relative')}
            />
          </label>
          <label className={LABEL}>
            Give up after (hours)
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="decimal"
              aria-label="Retrain timeout in hours"
              value={timeoutHours}
              onChange={(e) => setTimeoutHours(e.target.value)}
            />
          </label>
        </div>

        {settings.last_status === 'error' && settings.last_error && (
          <p className="text-[12px] text-danger-600 dark:text-danger-500">
            Last run error: {settings.last_error}
          </p>
        )}
        {formError && (
          <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
            {formError}
          </p>
        )}

        <div className="flex flex-wrap justify-end gap-2">
          <Button
            icon={Play}
            onClick={() => setConfirmRun(true)}
            disabled={!canRun}
            title={canRun ? undefined : 'Save an enabled schedule without problems first'}
          >
            Run now
          </Button>
          <Button
            variant="primary"
            icon={Save}
            onClick={() => save.mutate()}
            disabled={save.isPending}
          >
            {save.isPending ? 'Saving...' : 'Save schedule'}
          </Button>
        </div>
      </div>

      <Dialog
        open={confirmRun}
        onClose={() => setConfirmRun(false)}
        title="Retrain now"
        size="sm"
        footer={
          <>
            <Button onClick={() => setConfirmRun(false)}>Cancel</Button>
            <Button
              variant="primary"
              icon={Play}
              onClick={() => runNow.mutate()}
              disabled={runNow.isPending}
            >
              {runNow.isPending ? 'Starting...' : 'Start retrain'}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          This trains a new model now. It replaces the deployed model only if it beats it by the
          configured margin; the decision appears in the log below.
        </p>
        {runNow.error && (
          <p role="alert" className="mt-2 text-[12px] text-danger-600 dark:text-danger-500">
            {errorMessage(runNow.error)}
          </p>
        )}
      </Dialog>
    </Card>
  );
}

const DECISION_PILL: Record<RetrainDecisionStatus, { cls: string; label: string }> = {
  pending: { cls: 'pill-accent', label: 'Training' },
  deciding: { cls: 'pill-accent', label: 'Deciding' },
  promoted: { cls: 'pill-success', label: 'Promoted' },
  kept: { cls: 'pill-neutral', label: 'Kept current' },
  failed: { cls: 'pill-danger', label: 'Failed' },
  skipped: { cls: 'pill-neutral', label: 'Skipped' },
};

function DecisionLog({ deploymentId }: { deploymentId: string }) {
  const [pageRaw, setPage] = useState(0);
  const decisions = useQuery({
    queryKey: ['retrain-decisions', deploymentId, pageRaw],
    queryFn: () =>
      retrainApi.decisions(deploymentId, {
        limit: DEFAULT_PAGE_SIZE,
        offset: pageRaw * DEFAULT_PAGE_SIZE,
      }),
    enabled: !!deploymentId,
    // Keep polling while a retrain is still training or being decided.
    refetchInterval: (q) =>
      q.state.data?.items.some((d) => d.status === 'pending' || d.status === 'deciding')
        ? 5000
        : false,
  });
  const total = decisions.data?.total ?? 0;
  const page = clampPage(pageRaw, total);
  const items = decisions.data?.items ?? [];
  useEffect(() => {
    if (decisions.data && page !== pageRaw) setPage(page);
  }, [decisions.data, page, pageRaw]);

  return (
    <Card
      header={
        <>
          <span>Decision log</span>
          <span className="text-[12px] font-normal text-ink-500">{total} total</span>
        </>
      }
    >
      {decisions.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(decisions.error)}
        </p>
      )}
      {decisions.isLoading && <p className="text-[13px] text-ink-500">Loading decisions...</p>}
      {decisions.data && items.length === 0 && (
        <EmptyState
          icon={History}
          title="No retrains yet"
          description="Each scheduled retrain records whether the new model was promoted, and why."
        />
      )}
      {items.length > 0 && (
        <>
          <ul className="space-y-2">
            {items.map((d) => (
              <DecisionRow key={d.id} decision={d} />
            ))}
          </ul>
          <Pagination page={page} total={total} onPage={setPage} className="mt-3" />
        </>
      )}
    </Card>
  );
}

function DecisionRow({ decision: d }: { decision: RetrainDecision }) {
  const pill = DECISION_PILL[d.status];
  const hasNumbers = d.primary_metric && (d.current_value != null || d.candidate_value != null);
  return (
    <li className="rounded-xl border border-[#ececef] p-3 dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className={pill.cls}>{pill.label}</span>
        <span className="text-[12px] text-ink-500">{formatDateTime(d.created_at)}</span>
        {d.run_id && (
          <Link
            to={`/runs/${d.run_id}`}
            className="ml-auto text-[12px] text-accent-700 hover:underline dark:text-accent-400"
          >
            View run
          </Link>
        )}
      </div>
      {hasNumbers && (
        <p className="mt-2 flex flex-wrap items-center gap-x-2 font-mono text-[12px] tabular-nums text-ink-800 dark:text-ink-100">
          <span>{d.primary_metric}</span>
          <span>{formatMetric(d.current_value)}</span>
          <ArrowRight className="h-3.5 w-3.5 text-ink-400" aria-label="candidate" />
          <span>{formatMetric(d.candidate_value)}</span>
          {d.candidate_model_id && (
            <span className="font-sans text-ink-500">({d.candidate_model_id})</span>
          )}
          <span className="font-sans text-ink-500">
            {d.higher_is_better === false ? 'lower is better' : 'higher is better'} · margin{' '}
            {formatMargin(d.margin, d.margin_type)}
          </span>
        </p>
      )}
      {d.new_pipeline && d.previous_pipeline && (
        <p className="mt-1 text-[12px] text-ink-600 dark:text-ink-300">
          {d.previous_pipeline.name} v{d.previous_pipeline.version} replaced by v
          {d.new_pipeline.version}
        </p>
      )}
      {d.reason && <p className="mt-1 text-[12px] text-ink-600 dark:text-ink-300">{d.reason}</p>}
    </li>
  );
}
