/**
 * /workspaces/:wsId/monitoring — alert rules + deployment metrics.
 *
 * Rules on the left (enable / disable / delete, which ones fired), a
 * per-deployment metric time-series on the right. The metric panel
 * refreshes every 10 s; the rule list every 15 s.
 */

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Bell, BellRing, ChartLine, Plus, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { Dialog } from '@/components/Dialog';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { deploymentsApi, monitoringApi } from '@/api/endpoints';
import type { AlertComparator, AlertDestination, AlertRule } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { Switch } from '@/components/ui/Switch';
import { clampPage, paginate } from '@/components/ui/paginate';

const COMPARATORS: AlertComparator[] = ['gt', 'gte', 'lt', 'lte', 'eq'];
const COMPARATOR_LABEL: Record<AlertComparator, string> = {
  gt: 'above',
  gte: 'at or above',
  lt: 'below',
  lte: 'at or below',
  eq: 'equal to',
};
const DESTINATIONS: AlertDestination[] = ['slack', 'email', 'webhook'];
const DESTINATION_LABEL: Record<AlertDestination, string> = {
  slack: 'Slack',
  email: 'Email',
  webhook: 'Webhook',
};

const METRICS: Array<{ value: string; label: string }> = [
  { value: 'p95_latency_ms', label: 'p95 latency' },
  { value: 'p50_latency_ms', label: 'p50 latency' },
  { value: 'requests_per_minute', label: 'Requests / min' },
  { value: 'error_rate', label: 'Error rate' },
  { value: 'drift_score', label: 'Drift score' },
];

function formatWindow(seconds: number): string {
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  if (seconds % 60 === 0) return `${seconds / 60} min`;
  return `${seconds} s`;
}

export function Monitoring() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [selectedDeployment, setSelectedDeployment] = useState<string | null>(null);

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
  });

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, rules.data?.length ?? 0);
  const deploymentSlug = (id: string | null) =>
    id ? ((deployments.data ?? []).find((d) => d.id === id)?.endpoint_slug ?? id.slice(0, 8)) : null;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Monitoring"
        subtitle="Get notified when a deployment gets slow, fails or drifts, and watch its metrics."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setCreateOpen(true)}>
            New rule
          </Button>
        }
        breadcrumb={<BackButton />}
      />

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Card
          header={
            <>
              <Bell className="h-4 w-4 text-ink-500" aria-hidden />
              <span>Alert rules</span>
              {rules.data && (
                <span className="pill-neutral ml-auto tabular-nums">{rules.data.length}</span>
              )}
            </>
          }
        >
          {rules.isLoading && <p className="text-[13px] text-ink-500">Loading...</p>}
          {rules.error && <p className="error">{errorMessage(rules.error)}</p>}
          {(toggle.error || remove.error) && (
            <p className="error" role="alert">
              {errorMessage(toggle.error ?? remove.error)}
            </p>
          )}
          {rules.data && rules.data.length === 0 && (
            <p className="py-4 text-center text-[13px] text-ink-500">
              No rules yet. Use New rule to send a Slack, email or webhook message when a metric
              crosses a limit.
            </p>
          )}
          {rules.data && rules.data.length > 0 && (
            <>
              <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800" aria-label="Alert rules">
                {paginate(rules.data, page).map((r) => (
                  <RuleRow
                    key={r.id}
                    rule={r}
                    deploymentSlug={deploymentSlug(r.deployment_id)}
                    busy={
                      (toggle.isPending && toggle.variables?.id === r.id) ||
                      (remove.isPending && remove.variables === r.id)
                    }
                    onToggle={() => toggle.mutate(r)}
                    onDelete={() => {
                      if (window.confirm(`Delete alert rule "${r.name}"?`)) remove.mutate(r.id);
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
              <span>Deployment metrics</span>
            </>
          }
        >
          <label className="block">
            <span className="sr-only">Deployment</span>
            <select
              className="input w-full"
              value={selectedDeployment ?? ''}
              onChange={(e) => setSelectedDeployment(e.target.value || null)}
            >
              <option value="">Pick a deployment</option>
              {(deployments.data ?? []).map((d) => (
                <option key={d.id} value={d.id}>
                  {d.endpoint_slug}
                </option>
              ))}
            </select>
          </label>
          {selectedDeployment ? (
            <MetricChart deploymentId={selectedDeployment} />
          ) : (
            <p className="py-6 text-center text-[13px] text-ink-500">
              Pick a deployment to see its metrics over the last hour.
            </p>
          )}
        </Card>
      </div>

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
  onToggle,
  onDelete,
}: {
  rule: AlertRule;
  deploymentSlug: string | null;
  busy: boolean;
  onToggle: () => void;
  onDelete: () => void;
}) {
  return (
    <li className="flex items-start gap-3 py-2.5">
      <div className={`min-w-0 flex-1 ${rule.enabled ? '' : 'opacity-60'}`}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate text-[13px] font-medium text-ink-900 dark:text-ink-50">
            {rule.name}
          </span>
          {rule.last_status === 'fired' && (
            <span className="pill-danger gap-1">
              <BellRing className="h-3 w-3" aria-hidden />
              Fired
            </span>
          )}
          {!rule.enabled && <span className="pill-neutral">Off</span>}
        </div>
        <p className="mt-0.5 text-[12px] text-ink-500">
          <code className="font-mono text-ink-700 dark:text-ink-300">{rule.metric}</code>{' '}
          {COMPARATOR_LABEL[rule.comparator] ?? rule.comparator}{' '}
          <span className="font-medium text-ink-700 dark:text-ink-300">{rule.threshold}</span> over{' '}
          {formatWindow(rule.window_seconds)}, notify by{' '}
          {DESTINATION_LABEL[rule.destination_kind] ?? rule.destination_kind}
          {deploymentSlug ? (
            <>
              {' '}
              on <span className="font-mono">{deploymentSlug}</span>
            </>
          ) : (
            ' on all deployments'
          )}
        </p>
        {rule.last_fired_at && (
          <p className="mt-0.5 text-[12px] text-ink-500">
            Last fired {new Date(rule.last_fired_at).toLocaleString()}
          </p>
        )}
        {rule.last_error && (
          <p className="mt-0.5 break-words text-[12px] text-danger-600 dark:text-danger-500">
            {rule.last_error}
          </p>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-1">
        <Switch
          checked={rule.enabled}
          onChange={onToggle}
          disabled={busy}
          aria-label={`${rule.enabled ? 'Disable' : 'Enable'} ${rule.name}`}
        />
        <Button
          variant="ghost"
          icon={Trash2}
          aria-label={`Delete ${rule.name}`}
          onClick={onDelete}
          disabled={busy}
          className="!px-2 !py-1 hover:!text-danger-600 dark:hover:!text-danger-500"
        />
      </div>
    </li>
  );
}

function MetricChart({ deploymentId }: { deploymentId: string }) {
  const [metric, setMetric] = useState('p95_latency_ms');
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

  const label = METRICS.find((m) => m.value === metric)?.label ?? metric;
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
          line: { color: '#2563eb', width: 2 },
          marker: { size: 4 },
          name: label,
        },
      ],
      layout: {
        margin: { l: 48, r: 12, t: 12, b: 36 },
        height: 260,
        paper_bgcolor: 'rgba(0,0,0,0)',
        plot_bgcolor: 'rgba(0,0,0,0)',
        font: { color: '#71717a', size: 11 },
        yaxis: { title: { text: label }, gridcolor: 'rgba(113,113,122,0.2)' },
        xaxis: { gridcolor: 'rgba(113,113,122,0.2)' },
      },
    };
  }, [series.data, label]);

  return (
    <div className="mt-3 space-y-3">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Metric">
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
            {m.label}
          </button>
        ))}
      </div>
      {series.isLoading ? (
        <p className="text-[13px] text-ink-500">Loading...</p>
      ) : series.error ? (
        <p className="error">{errorMessage(series.error)}</p>
      ) : figure ? (
        <PlotlyFigure figure={figure} hideToolbar />
      ) : (
        <p className="py-6 text-center text-[13px] text-ink-500">
          No {label.toLowerCase()} data in the last hour.
        </p>
      )}
    </div>
  );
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
  const [name, setName] = useState('');
  const [metric, setMetric] = useState('p95_latency_ms');
  const [comparator, setComparator] = useState<AlertComparator>('gt');
  const [threshold, setThreshold] = useState('500');
  const [windowSec, setWindowSec] = useState('300');
  const [deploymentId, setDeploymentId] = useState('');
  const [destinationKind, setDestinationKind] = useState<AlertDestination>('slack');
  const [destinationConfig, setDestinationConfig] = useState(
    '{"webhook_url":"https://hooks.slack.com/services/..."}',
  );
  const [configError, setConfigError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: (config: Record<string, unknown>) =>
      monitoringApi.createRule(wsId, {
        name,
        metric,
        comparator,
        threshold: Number(threshold),
        window_seconds: Number(windowSec),
        deployment_id: deploymentId || null,
        destination_kind: destinationKind,
        destination_config: config,
      }),
    onSuccess: onSaved,
  });

  const submit = () => {
    let config: Record<string, unknown>;
    try {
      config = JSON.parse(destinationConfig || '{}') as Record<string, unknown>;
    } catch {
      setConfigError('Destination config is not valid JSON.');
      return;
    }
    setConfigError(null);
    save.mutate(config);
  };

  return (
    <Dialog open={open} onClose={onClose} title="New alert rule" size="md">
      <div className="space-y-3">
        <label className="field">
          <span className="muted small">Name</span>
          <input
            className="input w-full"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="p95 latency over 500 ms"
          />
        </label>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
          <label className="field">
            <span className="muted small">Metric</span>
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
                  {m.label}
                </option>
              ))}
            </datalist>
          </label>
          <label className="field">
            <span className="muted small">When it is</span>
            <select
              className="input w-full"
              value={comparator}
              onChange={(e) => setComparator(e.target.value as AlertComparator)}
            >
              {COMPARATORS.map((c) => (
                <option key={c} value={c}>
                  {COMPARATOR_LABEL[c]}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span className="muted small">Threshold</span>
            <input
              className="input w-full"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              type="number"
            />
          </label>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <label className="field">
            <span className="muted small">Window (seconds)</span>
            <input
              className="input w-full"
              value={windowSec}
              onChange={(e) => setWindowSec(e.target.value)}
              type="number"
            />
          </label>
          <label className="field">
            <span className="muted small">Deployment (optional)</span>
            <select
              className="input w-full"
              value={deploymentId}
              onChange={(e) => setDeploymentId(e.target.value)}
            >
              <option value="">All deployments</option>
              {deployments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.endpoint_slug}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="field">
          <span className="muted small">Destination</span>
          <select
            className="input w-full"
            value={destinationKind}
            onChange={(e) => setDestinationKind(e.target.value as AlertDestination)}
          >
            {DESTINATIONS.map((d) => (
              <option key={d} value={d}>
                {DESTINATION_LABEL[d]}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="muted small">Destination config (JSON)</span>
          <textarea
            className="input w-full font-mono text-xs"
            rows={3}
            value={destinationConfig}
            onChange={(e) => setDestinationConfig(e.target.value)}
          />
        </label>
        {(configError || save.error) && (
          <p className="error" role="alert">
            {configError ?? errorMessage(save.error)}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!name.trim() || save.isPending}
            onClick={submit}
          >
            {save.isPending ? 'Saving...' : 'Save'}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
