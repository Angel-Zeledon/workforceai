/**
 * Alert rules + deployment metrics (Deployments > Health).
 *
 * Rules on the left (enable / disable / delete, which ones fired), a
 * per-deployment metric time-series on the right. The metric panel
 * refreshes every 10 s; the rule list every 15 s.
 */

import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { Bell, BellRing, ChartLine, Plus, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { Dialog } from '@/components/Dialog';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { StatusChip } from '@/components/deploy/StatusChip';
import { deploymentsApi, monitoringApi } from '@/api/endpoints';
import type { AlertComparator, AlertDestination, AlertRule } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Pagination } from '@/components/ui/Pagination';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Switch } from '@/components/ui/Switch';
import { ConfirmDeleteDialog } from '@/components/automation/ConfirmDeleteDialog';
import { PLOT_COLORS, usePlotlyTheme } from '@/hooks/usePlotlyTheme';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime, formatDecimal } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const COMPARATORS: AlertComparator[] = ['gt', 'gte', 'lt', 'lte', 'eq'];
const COMPARATOR_LABEL = {
  gt: 'rules.comparator.gt',
  gte: 'rules.comparator.gte',
  lt: 'rules.comparator.lt',
  lte: 'rules.comparator.lte',
  eq: 'rules.comparator.eq',
} as const satisfies Record<AlertComparator, string>;
const DESTINATIONS: AlertDestination[] = ['slack', 'email', 'webhook'];
const DESTINATION_LABEL = {
  slack: 'rules.destination.slack',
  email: 'rules.destination.email',
  webhook: 'rules.destination.webhook',
} as const satisfies Record<AlertDestination, string>;

const METRICS = [
  { value: 'p95_latency_ms', label: 'rules.metric.p95' },
  { value: 'p50_latency_ms', label: 'rules.metric.p50' },
  { value: 'requests_per_minute', label: 'rules.metric.rpm' },
  { value: 'error_rate', label: 'rules.metric.errorRate' },
  { value: 'drift_score', label: 'rules.metric.driftScore' },
  { value: 'slo_breach', label: 'rules.metric.sloBreach' },
] as const;

function formatWindow(t: TFunction<'monitoring'>, seconds: number): string {
  if (seconds % 3600 === 0) return t('rules.window.hours', { n: seconds / 3600 });
  if (seconds % 60 === 0) return t('rules.window.minutes', { n: seconds / 60 });
  return t('rules.window.seconds', { n: seconds });
}

/** Alert rules + metric chart. Shared by the Deployments "Health" tab and the legacy /monitoring page. */
export function MonitoringBody({ wsId }: { wsId: string }) {
  const { t } = useTranslation('monitoring');
  const qc = useQueryClient();
  // Alert rules are workspace-scoped writes: read-only roles only browse.
  const { canWrite } = useWorkspaceAccess(wsId);
  const [createOpen, setCreateOpen] = useState(false);
  const [selectedDeployment, setSelectedDeployment] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<AlertRule | null>(null);

  const deployments = useQuery({
    queryKey: ['deployments', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
  });

  const rules = useQuery({
    queryKey: ['alert-rules', wsId],
    queryFn: () => monitoringApi.listRules(wsId),
    enabled: !!wsId,
    refetchInterval: 15_000,
  });

  const refreshRules = () => void qc.invalidateQueries({ queryKey: ['alert-rules', wsId] });
  const toggle = useMutation({
    mutationFn: (r: AlertRule) => monitoringApi.patchRule(r.id, { enabled: !r.enabled }),
    onSettled: refreshRules,
  });
  const remove = useMutation({
    mutationFn: (id: string) => monitoringApi.deleteRule(id),
    onSettled: refreshRules,
    onSuccess: () => setDeleting(null),
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, rules.data?.length ?? 0);
  const deploymentSlug = (id: string | null) =>
    id ? ((deployments.data ?? []).find((d) => d.id === id)?.endpoint_slug ?? id.slice(0, 8)) : null;

  return (
    <div className="space-y-5">
      {canWrite && (
        <div className="flex justify-end">
          <Button variant="primary" icon={Plus} onClick={() => setCreateOpen(true)}>
            {t('rules.newRule')}
          </Button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Card
          header={
            <>
              <Bell className="h-4 w-4 text-ink-500" aria-hidden />
              <span>{t('rules.alertRules')}</span>
              {rules.data && (
                <span className="pill-neutral ml-auto tabular-nums">{rules.data.length}</span>
              )}
            </>
          }
        >
          {rules.isLoading && (
            <p className="text-[13px] text-ink-500">{t('states.loading', { ns: 'common' })}</p>
          )}
          {rules.error && <ErrorBanner error={rules.error} />}
          {toggle.error && (
            <p className="error" role="alert">
              {errorMessage(toggle.error)}
            </p>
          )}
          {rules.data && rules.data.length === 0 && (
            <p className="py-4 text-center text-[13px] text-ink-500">
              {t('rules.empty')}
            </p>
          )}
          {rules.data && rules.data.length > 0 && (
            <>
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800" aria-label={t('rules.alertRules')}>
                {paginate(rules.data, page).map((r) => (
                  <RuleRow
                    key={r.id}
                    rule={r}
                    deploymentSlug={deploymentSlug(r.deployment_id)}
                    busy={
                      (toggle.isPending && toggle.variables?.id === r.id) ||
                      (remove.isPending && remove.variables === r.id)
                    }
                    canWrite={canWrite}
                    onToggle={() => toggle.mutate(r)}
                    onDelete={() => {
                      remove.reset();
                      setDeleting(r);
                    }}
                  />
                ))}
              </ul>
              <Pagination
                page={page}
                total={rules.data.length}
                onPage={setPage}
                className="mt-2"
              />
            </>
          )}
        </Card>

        <Card
          header={
            <>
              <ChartLine className="h-4 w-4 text-ink-500" aria-hidden />
              <span>{t('rules.metricsTitle')}</span>
            </>
          }
        >
          <HelpLabel help="deploy.monDeployment" label=<span className="sr-only">{t('rules.deploymentLabel')}</span> className="block">
            <select
              className="input w-full"
              value={selectedDeployment ?? ''}
              onChange={(e) => setSelectedDeployment(e.target.value || null)}
            >
              <option value="">{t('rules.pickDeployment')}</option>
              {(deployments.data ?? []).map((d) => (
                <option key={d.id} value={d.id}>
                  {d.endpoint_slug}
                </option>
              ))}
            </select>
          </HelpLabel>
          {selectedDeployment ? (
            <MetricChart deploymentId={selectedDeployment} />
          ) : (
            <p className="py-6 text-center text-[13px] text-ink-500">
              {t('rules.pickHint')}
            </p>
          )}
        </Card>
      </div>

      <ConfirmDeleteDialog
        open={deleting !== null}
        title={t('rules.deleteTitle')}
        body={t('rules.deleteConfirm', { name: deleting?.name })}
        confirmLabel={t('actions.delete', { ns: 'common' })}
        pendingLabel={t('rules.deleting')}
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
        onClose={() => setDeleting(null)}
      />

      <NewRuleDialog
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        wsId={wsId}
        deployments={deployments.data ?? []}
        onSaved={() => {
          setCreateOpen(false);
          refreshRules();
        }}
      />
    </div>
  );
}

function RuleRow({
  rule,
  deploymentSlug,
  busy,
  canWrite,
  onToggle,
  onDelete,
}: {
  rule: AlertRule;
  deploymentSlug: string | null;
  busy: boolean;
  canWrite: boolean;
  onToggle: () => void;
  onDelete: () => void;
}) {
  const { t } = useTranslation('monitoring');
  const sentenceValues = {
    comparator: COMPARATOR_LABEL[rule.comparator] ? t(COMPARATOR_LABEL[rule.comparator]) : rule.comparator,
    window: formatWindow(t, rule.window_seconds),
    destination: DESTINATION_LABEL[rule.destination_kind]
      ? t(DESTINATION_LABEL[rule.destination_kind])
      : rule.destination_kind,
  };
  const sentenceParts = {
    metric: <code className="font-mono text-ink-700 dark:text-ink-300">{rule.metric}</code>,
    threshold: <span className="font-medium text-ink-700 dark:text-ink-300">{rule.threshold}</span>,
    slug: <span className="font-mono">{deploymentSlug}</span>,
  };
  return (
    <li className="flex items-start gap-3 py-2.5">
      <div className={`min-w-0 flex-1 ${rule.enabled ? '' : 'opacity-60'}`}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">
            {rule.name}
          </span>
          {rule.last_status === 'fired' && (
            <StatusChip tone="danger" icon={BellRing}>
              {t('rules.fired')}
            </StatusChip>
          )}
          {!rule.enabled && <span className="pill-neutral">{t('rules.off')}</span>}
        </div>
        <p className="mt-0.5 text-[12px] text-ink-500">
          <Trans
            t={t}
            i18nKey={deploymentSlug ? 'rules.sentence' : 'rules.sentenceAll'}
            values={sentenceValues}
            components={sentenceParts}
          />
        </p>
        {rule.last_fired_at && (
          <p className="mt-0.5 text-[12px] text-ink-500">
            {t('rules.lastFired', { date: formatDateTime(rule.last_fired_at) })}
          </p>
        )}
        {rule.last_error && (
          <details className="mt-0.5 text-[12px] text-danger-700 dark:text-danger-500">
            <summary className="cursor-pointer">{t('rules.deliveryFailed')}</summary>
            <code className="mt-0.5 block break-words font-mono text-[11px]">{rule.last_error}</code>
          </details>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Switch
          checked={rule.enabled}
          onChange={onToggle}
          disabled={busy || !canWrite}
          aria-label={t(rule.enabled ? 'rules.disableAria' : 'rules.enableAria', { name: rule.name })}
        />
        {canWrite && (
          <Button
            variant="ghost"
            icon={Trash2}
            aria-label={t('rules.deleteAria', { name: rule.name })}
            onClick={onDelete}
            disabled={busy}
            className="!px-2 !py-1 hover:!text-danger-600 dark:hover:!text-danger-500"
          />
        )}
      </div>
    </li>
  );
}

function MetricChart({ deploymentId }: { deploymentId: string }) {
  const { t } = useTranslation('monitoring');
  const [metric, setMetric] = useState('p95_latency_ms');
  const plot = usePlotlyTheme();
  const series = useQuery({
    queryKey: ['metrics', deploymentId, metric],
    queryFn: () =>
      monitoringApi.metrics(deploymentId, {
        metric,
        since_seconds: 3600,
        limit: 500,
      }),
    refetchInterval: 10_000,
  });

  const known = METRICS.find((m) => m.value === metric);
  const label = known ? t(known.label) : metric;
  const figure = useMemo(() => {
    const points = series.data?.points ?? [];
    if (points.length === 0) return null;
    return {
      data: [
        {
          type: 'scatter' as const,
          mode: 'lines+markers' as const,
          x: points.map((p) => p.ts),
          y: points.map((p) => p.value),
          line: { color: PLOT_COLORS.primary, width: 2 },
          marker: { size: 4 },
          name: label,
        },
      ],
      layout: {
        margin: { l: 48, r: 12, t: 12, b: 36 },
        height: 260,
        paper_bgcolor: 'rgba(0,0,0,0)',
        plot_bgcolor: 'rgba(0,0,0,0)',
        font: { color: plot.fontColor, size: 11, family: plot.fontFamily },
        yaxis: { title: { text: label }, gridcolor: plot.gridColor, zerolinecolor: plot.gridColor },
        xaxis: { gridcolor: plot.gridColor, zerolinecolor: plot.gridColor },
      },
    };
  }, [series.data, label, plot]);

  // Text alternative for the chart (WCAG 1.1.1): metric, point count, range, latest value.
  const summary = useMemo(() => {
    const values = (series.data?.points ?? []).map((p) => p.value);
    if (values.length === 0) return '';
    return t('rules.chartSummary', {
      metric: label,
      count: values.length,
      min: formatDecimal(Math.min(...values), 2),
      max: formatDecimal(Math.max(...values), 2),
      last: formatDecimal(values[values.length - 1], 2),
    });
  }, [series.data, label, t]);

  return (
    <div className="mt-3 space-y-3">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label={t('rules.metricGroupAria')}>
        {METRICS.map((m) => (
          <button
            key={m.value}
            type="button"
            aria-pressed={metric === m.value}
            onClick={() => setMetric(m.value)}
            className={`rounded-[7px] px-2.5 py-1 text-[12px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
              metric === m.value
                ? 'bg-accent-600 text-white'
                : 'bg-ink-100 text-ink-700 hover:bg-ink-200 dark:bg-ink-800 dark:text-ink-300 dark:hover:bg-ink-700'
            }`}
          >
            {t(m.label)}
          </button>
        ))}
      </div>
      {series.isLoading ? (
        <p className="text-[13px] text-ink-500">{t('states.loading', { ns: 'common' })}</p>
      ) : series.error ? (
        <ErrorBanner error={series.error} />
      ) : figure ? (
        <figure className="m-0">
          <PlotlyFigure figure={figure} hideToolbar ariaLabel={label} />
          <figcaption className="sr-only">
            {summary}
          </figcaption>
        </figure>
      ) : (
        <p className="py-6 text-center text-[13px] text-ink-500">
          {t('rules.noData', { metric: label.toLowerCase() })}
        </p>
      )}
    </div>
  );
}

/** Destination config the API expects, or null when the field is empty or malformed. */
function destinationConfigFor(
  kind: AlertDestination,
  raw: string,
): Record<string, unknown> | null {
  const value = raw.trim();
  if (!value) return null;
  if (kind === 'email') {
    const to = value
      .split(/[\s,;]+/)
      .map((v) => v.trim())
      .filter(Boolean);
    const ok = to.length > 0 && to.every((a) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(a));
    return ok ? { to } : null;
  }
  try {
    const u = new URL(value);
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
  } catch {
    return null;
  }
  return kind === 'slack' ? { webhook_url: value } : { url: value };
}

function NewRuleDialog({
  open,
  onClose,
  wsId,
  deployments,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  wsId: string;
  deployments: { id: string; endpoint_slug: string }[];
  onSaved: () => void;
}) {
  const { t } = useTranslation('monitoring');
  const [name, setName] = useState('');
  const [metric, setMetric] = useState('p95_latency_ms');
  const [comparator, setComparator] = useState<AlertComparator>('gt');
  const [threshold, setThreshold] = useState('500');
  const [windowSec, setWindowSec] = useState('300');
  const [deploymentId, setDeploymentId] = useState('');
  const [destinationKind, setDestinationKind] = useState<AlertDestination>('slack');
  const [destinationValue, setDestinationValue] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  const reset = () => {
    setName('');
    setMetric('p95_latency_ms');
    setComparator('gt');
    setThreshold('500');
    setWindowSec('300');
    setDeploymentId('');
    setDestinationKind('slack');
    setDestinationValue('');
    setFormError(null);
    save.reset();
  };
  const close = () => {
    reset();
    onClose();
  };

  const save = useMutation({
    mutationFn: (body: { threshold: number; window: number; config: Record<string, unknown> }) =>
      monitoringApi.createRule(wsId, {
        name: name.trim(),
        metric: metric.trim(),
        comparator,
        threshold: body.threshold,
        window_seconds: body.window,
        deployment_id: deploymentId || null,
        destination_kind: destinationKind,
        destination_config: body.config,
      }),
    onSuccess: () => {
      reset();
      onSaved();
    },
  });

  const submit = () => {
    const thresholdNum = threshold.trim() === '' ? NaN : Number(threshold);
    if (!Number.isFinite(thresholdNum)) {
      setFormError(t('rules.thresholdInvalid'));
      return;
    }
    const windowNum = windowSec.trim() === '' ? NaN : Number(windowSec);
    if (!Number.isInteger(windowNum) || windowNum <= 0) {
      setFormError(t('rules.windowInvalid'));
      return;
    }
    const config = destinationConfigFor(destinationKind, destinationValue);
    if (!config) {
      setFormError(t(`rules.destinationInvalid.${destinationKind}`));
      return;
    }
    setFormError(null);
    save.mutate({ threshold: thresholdNum, window: windowNum, config });
  };

  return (
    <Dialog open={open} onClose={close} title={t('rules.newTitle')} size="md">
      <div className="space-y-3">
        <HelpLabel help="deploy.monRuleName" label=<span className="muted small">{t('fields.name', { ns: 'common' })}</span> className="field">
          <input
            className="input w-full"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('rules.namePlaceholder')}
          />
        </HelpLabel>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <div className="flex items-center gap-1">
            <label className="field">
            <span className="muted small inline-flex items-center gap-1">
              {t('rules.metricLabel')}
              <InfoTooltip label={t('rules.help.metricAria')}>{t('rules.help.metric')}</InfoTooltip>
            </span>
            {/* Free text (the server accepts any metric key); the list suggests the common ones. */}
            <input
              className="input w-full font-mono text-[12.5px]"
              value={metric}
              onChange={(e) => setMetric(e.target.value)}
              list="alert-metric-options"
            />
            <datalist id="alert-metric-options">
              {METRICS.map((m) => (
                <option key={m.value} value={m.value}>
                  {t(m.label)}
                </option>
              ))}
            </datalist>
          </label>
            <HelpTip id="deploy.monMetric" />
          </div>
          <HelpLabel help="deploy.monComparator" label=<span className="muted small inline-flex items-center gap-1">
              {t('rules.comparatorLabel')}
              <InfoTooltip label={t('rules.help.comparatorAria')}>{t('rules.help.comparator')}</InfoTooltip>
            </span> className="field">
            <select
              className="input w-full"
              value={comparator}
              onChange={(e) => setComparator(e.target.value as AlertComparator)}
            >
              {COMPARATORS.map((c) => (
                <option key={c} value={c}>
                  {t(COMPARATOR_LABEL[c])}
                </option>
              ))}
            </select>
          </HelpLabel>
          <HelpLabel help="deploy.monThreshold" label=<span className="muted small inline-flex items-center gap-1">
              {t('rules.thresholdLabel')}
              <InfoTooltip label={t('rules.help.thresholdAria')}>{t('rules.help.threshold')}</InfoTooltip>
            </span> className="field">
            <input
              className="input w-full"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              type="number"
            />
          </HelpLabel>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <HelpLabel help="deploy.monitorWindow" label=<span className="muted small inline-flex items-center gap-1">
              {t('rules.windowLabel')}
              <InfoTooltip label={t('rules.help.windowAria')}>{t('rules.help.window')}</InfoTooltip>
            </span> className="field">
            <input
              className="input w-full"
              value={windowSec}
              onChange={(e) => setWindowSec(e.target.value)}
              type="number"
            />
          </HelpLabel>
          <HelpLabel help="deploy.monDeployment" label=<span className="muted small">{t('rules.deploymentOptional')}</span> className="field">
            <select
              className="input w-full"
              value={deploymentId}
              onChange={(e) => setDeploymentId(e.target.value)}
            >
              <option value="">{t('rules.allDeployments')}</option>
              {deployments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.endpoint_slug}
                </option>
              ))}
            </select>
          </HelpLabel>
        </div>
        <HelpLabel help="deploy.actionDestination" label=<span className="muted small">{t('rules.destinationLabel')}</span> className="field">
          <select
            className="input w-full"
            value={destinationKind}
            onChange={(e) => setDestinationKind(e.target.value as AlertDestination)}
          >
            {DESTINATIONS.map((d) => (
              <option key={d} value={d}>
                {t(DESTINATION_LABEL[d])}
              </option>
            ))}
          </select>
        </HelpLabel>
        <label className="field">
          <span className="muted small inline-flex items-center gap-1">
            {t(`rules.destinationValueLabel.${destinationKind}`)}
            <InfoTooltip label={t('rules.help.destinationAria')}>
              {t(`rules.help.destinationValue.${destinationKind}`)}
            </InfoTooltip>
          </span>
          <input
            className="input w-full"
            type={destinationKind === 'email' ? 'text' : 'url'}
            inputMode={destinationKind === 'email' ? 'email' : 'url'}
            autoComplete="off"
            value={destinationValue}
            onChange={(e) => setDestinationValue(e.target.value)}
            placeholder={t(`rules.destinationPlaceholder.${destinationKind}`)}
          />
        </label>
        {(formError || save.error) && (
          <p className="error" role="alert">
            {formError ?? errorMessage(save.error)}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={close}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button
            variant="primary"
            disabled={!name.trim() || save.isPending}
            onClick={submit}
          >
            {save.isPending ? t('rules.saving') : t('actions.save', { ns: 'common' })}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
