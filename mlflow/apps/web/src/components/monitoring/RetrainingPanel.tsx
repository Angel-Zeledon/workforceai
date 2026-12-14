/**
 * Guarded scheduled retraining for an in-house deployment: the schedule
 * (frequency, primary metric, promotion margin) and the decision log that
 * records every promoted / kept / failed / skipped retrain with its numbers.
 */

import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, ArrowRight, History, Play, RotateCw, Save } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { retrainApi, schedulesApi } from '@/api/endpoints';
import type { TFunction } from 'i18next';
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
import { formatFixed, formatInteger } from '@/i18n/format';
import {
  RETRAIN_FREQUENCIES,
  formatDateTime,
  formatMargin,
  formatMetric,
  frequencyOptions,
  frequencyToBody,
  frequencyValue,
  presetOptions,
} from './monitoring.helpers';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'text-[12px] font-medium text-ink-600 dark:text-ink-300';

export function RetrainingPanel({
  deploymentId,
  canAdmin = true,
}: {
  deploymentId: string;
  /** False for non-admins: the API requires an admin to save or run a retrain. */
  canAdmin?: boolean;
}) {
  const { t } = useTranslation('monitoring');
  const settings = useQuery({
    queryKey: ['retrain-settings', deploymentId],
    queryFn: () => retrainApi.settings(deploymentId),
    enabled: !!deploymentId,
  });
  return (
    <div className="space-y-4">
      {settings.error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(settings.error)}
        </p>
      )}
      {settings.isLoading && (
        <p className="text-[13px] text-ink-500">{t('retrain.loadingSettings')}</p>
      )}
      {settings.data && (
        <ScheduleCard
          key={settings.data.schedule_id ?? 'new'}
          deploymentId={deploymentId}
          settings={settings.data}
          canAdmin={canAdmin}
        />
      )}
      <DecisionLog deploymentId={deploymentId} />
    </div>
  );
}

function ScheduleCard({
  deploymentId,
  settings,
  canAdmin,
}: {
  deploymentId: string;
  settings: RetrainSettings;
  canAdmin: boolean;
}) {
  const { t } = useTranslation('monitoring');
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
  const [excludeActed, setExcludeActed] = useState(settings.exclude_acted ?? true);
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmRun, setConfirmRun] = useState(false);

  const metricNames = Object.keys(settings.current_metrics);
  const autoLabel =
    !settings.primary_metric && settings.effective_primary_metric
      ? t('retrain.autoWith', { metric: settings.effective_primary_metric })
      : t('retrain.auto');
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
      // An empty field means "use the default"; 0 typed on purpose means any improvement.
      const blank = margin.trim() === '';
      const raw = Number(blank ? '0' : margin.trim());
      if (!Number.isFinite(raw) || raw < 0) throw new Error(t('retrain.marginInvalid'));
      if (marginType === 'relative' && raw > 100) {
        throw new Error(t('retrain.relativeTooHigh'));
      }
      const timeout = Number(timeoutHours.trim());
      if (!Number.isFinite(timeout) || timeout <= 0) {
        throw new Error(t('retrain.timeoutInvalid'));
      }
      return retrainApi.saveSettings(deploymentId, {
        enabled,
        pipeline_spec_id: settings.pipeline_spec_id,
        primary_metric: metric || null,
        ...(blank
          ? {}
          : { margin: marginType === 'relative' ? raw / 100 : raw, margin_type: marginType }),
        timeout_hours: timeout,
        exclude_acted: excludeActed,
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
          <span>{t('retrain.title')}</span>
          <InfoTooltip label={t('retrain.aboutAria')}>{t('retrain.about')}</InfoTooltip>
        </>
      }
    >
      <fieldset disabled={!canAdmin} className="m-0 min-w-0 space-y-4 border-0 p-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1">
            <label className="flex items-center gap-2.5 text-[13px] text-ink-800 dark:text-ink-100">
            <Switch checked={enabled} onChange={setEnabled} aria-label={t('retrain.switchAria')} />
            {t('retrain.switch')}
          </label>
            <HelpTip id="deploy.monAutoRetrain" />
          </div>
          <span className="text-[12px] text-ink-500">
            {settings.last_run_at
              ? t('retrain.lastRun', { date: formatDateTime(settings.last_run_at) })
              : t('retrain.notRun')}
          </span>
        </div>

        <dl className="grid gap-2 rounded-lg bg-ink-50 px-3 py-2.5 text-[12px] dark:bg-ink-800/60 sm:grid-cols-2">
          <div>
            <dt className="text-ink-500">{t('retrain.deployedModel')}</dt>
            <dd className="font-medium text-ink-900 dark:text-ink-50">
              {settings.current_pipeline
                ? t('retrain.pipelineVersion', {
                    name: settings.current_pipeline.name,
                    version: settings.current_pipeline.version,
                  })
                : '-'}
            </dd>
          </div>
          <div>
            <dt className="text-ink-500">{t('retrain.retrainsWith')}</dt>
            <dd className="font-medium text-ink-900 dark:text-ink-50">
              {recipe
                ? dataset
                  ? t('retrain.onDataset', {
                      name: recipe.name,
                      version: recipe.version,
                      dataset: dataset.version,
                    })
                  : t('retrain.pipelineVersion', { name: recipe.name, version: recipe.version })
                : '-'}
            </dd>
          </div>
          <div className="sm:col-span-2">
            <dt className="text-ink-500">{t('retrain.currentMetrics')}</dt>
            <dd className="font-mono tabular-nums text-ink-800 dark:text-ink-100">
              {metricNames.length
                ? metricNames
                    .map((m) => `${m} ${formatMetric(settings.current_metrics[m])}`)
                    .join(' · ')
                : t('retrain.noneRecorded')}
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
          <HelpLabel help="deploy.retrainFrequency" label={t('retrain.frequency')} className={LABEL}>
            <Select
              className="mt-1"
              aria-label={t('retrain.frequencyAria')}
              options={frequencyOptions(
                t,
                presetOptions(t, RETRAIN_FREQUENCIES),
                settings.interval_seconds,
                settings.cron,
              )}
              value={frequency}
              onChange={setFrequency}
              disabled={!enabled}
            />
          </HelpLabel>
          <HelpLabel help="deploy.retrainMetric" label={t('retrain.primaryMetric')} className={LABEL}>
            <Select
              className="mt-1"
              aria-label={t('retrain.primaryMetric')}
              options={metricOptions}
              value={metric}
              onChange={setMetric}
            />
          </HelpLabel>
          <HelpLabel help="deploy.requiredImprovement" label={t('retrain.improvement')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="decimal"
              aria-label={t('retrain.improvement')}
              value={margin}
              onChange={(e) => setMargin(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="deploy.marginType" label={t('retrain.marginType')} className={LABEL}>
            <Select
              className="mt-1"
              aria-label={t('retrain.marginType')}
              options={[
                { value: 'absolute', label: t('retrain.marginAbsolute') },
                { value: 'relative', label: t('retrain.marginRelative') },
              ]}
              value={marginType}
              onChange={(v) => setMarginType(v as 'absolute' | 'relative')}
            />
          </HelpLabel>
          <HelpLabel help="deploy.retrainTimeout" label={t('retrain.timeout')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="decimal"
              aria-label={t('retrain.timeoutAria')}
              value={timeoutHours}
              onChange={(e) => setTimeoutHours(e.target.value)}
            />
          </HelpLabel>
        </div>

        <div className="flex items-start gap-3">
          <Switch
            checked={excludeActed}
            onChange={setExcludeActed}
            disabled={!canAdmin}
            aria-label={t('retrain.excludeActed')}
          />
          <div className="text-[13px]">
            <HelpLabel help="deploy.excludeActed" label={t('retrain.excludeActed')} className="text-ink-800 dark:text-ink-100">
              <span className="block text-[12px] text-ink-500">{t('retrain.excludeActedHint')}</span>
            </HelpLabel>
          </div>
        </div>

        {settings.last_status === 'error' && settings.last_error && (
          <p className="text-[12px] text-danger-700 dark:text-danger-500">
            {t('retrain.lastError', { error: settings.last_error })}
          </p>
        )}
        {formError && (
          <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
            {formError}
          </p>
        )}

        {!canAdmin && (
          <p className="text-[12px] text-ink-500">{t('retrain.adminOnly')}</p>
        )}
        {canAdmin && (
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            icon={Play}
            onClick={() => setConfirmRun(true)}
            disabled={!canRun}
            title={canRun ? undefined : t('retrain.runNowDisabled')}
          >
            {t('retrain.runNow')}
          </Button>
          <Button
            variant="primary"
            icon={Save}
            onClick={() => save.mutate()}
            disabled={save.isPending}
          >
            {save.isPending ? t('retrain.saving') : t('retrain.save')}
          </Button>
        </div>
        )}
      </fieldset>

      <Dialog
        open={confirmRun}
        onClose={() => setConfirmRun(false)}
        title={t('retrain.confirmTitle')}
        size="sm"
        footer={
          <>
            <Button onClick={() => setConfirmRun(false)}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button
              variant="primary"
              icon={Play}
              onClick={() => runNow.mutate()}
              disabled={runNow.isPending}
            >
              {runNow.isPending ? t('retrain.starting') : t('retrain.start')}
            </Button>
          </>
        }
      >
        <p className="text-[13px] text-ink-700 dark:text-ink-200">
          {t('retrain.confirmBody')}
        </p>
        {runNow.error && (
          <p role="alert" className="mt-2 text-[12px] text-danger-700 dark:text-danger-500">
            {errorMessage(runNow.error)}
          </p>
        )}
      </Dialog>
    </Card>
  );
}

const DECISION_PILL = {
  pending: { tone: 'accent', label: 'retrain.decision.pending' },
  deciding: { tone: 'accent', label: 'retrain.decision.deciding' },
  promoted: { tone: 'success', label: 'retrain.decision.promoted' },
  kept: { tone: 'neutral', label: 'retrain.decision.kept' },
  failed: { tone: 'danger', label: 'retrain.decision.failed' },
  skipped: { tone: 'neutral', label: 'retrain.decision.skipped' },
} as const satisfies Record<RetrainDecisionStatus, { tone: ChipTone; label: string }>;

function DecisionLog({ deploymentId }: { deploymentId: string }) {
  const { t } = useTranslation('monitoring');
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
          <WithHelp id="deploy.decisionLog">{t('retrain.logTitle')}</WithHelp>
          <span className="text-[12px] font-normal text-ink-500">
            {t('retrain.total', { n: formatInteger(total) })}
          </span>
        </>
      }
    >
      {decisions.error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(decisions.error)}
        </p>
      )}
      {decisions.isLoading && <p className="text-[13px] text-ink-500">{t('retrain.loadingDecisions')}</p>}
      {decisions.data && items.length === 0 && (
        <EmptyState
          icon={History}
          title={t('retrain.emptyTitle')}
          description={t('retrain.emptyBody')}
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

/** Sentence for a decision: translated by code, the server's English text as fallback. */
/** Plain lines for what else the retrain did (rows left out, the action rule). */
function actionNotes(t: TFunction<'monitoring'>, d: RetrainDecision): string[] {
  const n = d.action_notes;
  if (!n) return [];
  const out: string[] = [];
  if (n.excluded_acted_rows) out.push(t('retrain.notes.excluded', { n: formatInteger(n.excluded_acted_rows) }));
  if (n.excluded_acted_rows_skipped)
    out.push(t('retrain.notes.excludedSkipped', { n: formatInteger(n.excluded_acted_rows_skipped) }));
  const rule = n.decision_rule;
  if (rule?.needs_review) out.push(t('retrain.notes.ruleReview'));
  else if (rule?.recalibrated_at)
    out.push(
      t('retrain.notes.ruleRecalculated', {
        before: rule.previous_threshold == null ? '-' : formatFixed(rule.previous_threshold, 4),
        after: formatFixed(rule.threshold, 4),
      }),
    );
  return out;
}

function reasonText(t: TFunction<'monitoring'>, d: RetrainDecision): string | null {
  if (d.reason_code) {
    const params: Record<string, string> = { ...(d.reason_params ?? {}) };
    if (params.run_status) {
      params.run_status = t(`retrain.runStatus.${params.run_status}`, {
        defaultValue: params.run_status,
      });
    }
    const text = t(`retrain.reasons.${d.reason_code}` as 'retrain.reasons.retrain_external', {
      ...params,
      defaultValue: '',
    });
    if (text) return text;
  }
  return d.reason;
}

function DecisionRow({ decision: d }: { decision: RetrainDecision }) {
  const { t } = useTranslation('monitoring');
  const pill = DECISION_PILL[d.status];
  const hasNumbers = d.primary_metric && (d.current_value != null || d.candidate_value != null);
  return (
    <li className="rounded-xl border border-[#ececef] p-3 dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusChip tone={pill.tone}>{t(pill.label)}</StatusChip>
        <span className="text-[12px] text-ink-500">{formatDateTime(d.created_at)}</span>
        {d.run_id && (
          <Link
            to={`/runs/${d.run_id}`}
            className="ml-auto text-[12px] text-accent-700 hover:underline dark:text-accent-400"
          >
            {t('retrain.viewRun')}
          </Link>
        )}
      </div>
      {hasNumbers && (
        <p className="mt-2 flex flex-wrap items-center gap-x-2 font-mono text-[12px] tabular-nums text-ink-800 dark:text-ink-100">
          <span>{d.primary_metric}</span>
          <span>{formatMetric(d.current_value)}</span>
          <ArrowRight className="h-3.5 w-3.5 text-ink-500 dark:text-ink-400" aria-label={t('retrain.candidateAria')} />
          <span>{formatMetric(d.candidate_value)}</span>
          {d.candidate_model_id && (
            <span className="font-sans text-ink-500">({d.candidate_model_id})</span>
          )}
          <span className="font-sans text-ink-500">
            {t(d.higher_is_better === false ? 'retrain.lowerBetter' : 'retrain.higherBetter', {
              margin: formatMargin(d.margin, d.margin_type),
            })}
          </span>
        </p>
      )}
      {d.new_pipeline && d.previous_pipeline && (
        <p className="mt-1 text-[12px] text-ink-600 dark:text-ink-300">
          {t('retrain.replaced', {
            name: d.previous_pipeline.name,
            from: d.previous_pipeline.version,
            to: d.new_pipeline.version,
          })}
        </p>
      )}
      {d.reason && (
        <p className="mt-1 text-[12px] text-ink-600 dark:text-ink-300" title={d.reason}>
          {reasonText(t, d)}
        </p>
      )}
      {actionNotes(t, d).map((line) => (
        <p key={line} className="mt-1 text-[12px] text-ink-600 dark:text-ink-300">
          {line}
        </p>
      ))}
    </li>
  );
}
