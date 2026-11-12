/**
 * Drift alerting for one deployment (in-house or external): per-feature PSI
 * thresholds checked on a schedule, an on-demand check, and the alert log.
 * `DriftAlertList` is also used workspace-wide on the drift dashboard.
 */

import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, BellOff, Check, Plus, RefreshCw, Save, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { driftAlertsApi } from '@/api/endpoints';
import type { DriftAlert, DriftAlertStatus, DriftSettings } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Pagination } from '@/components/ui/Pagination';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { DEFAULT_PAGE_SIZE, clampPage } from '@/components/ui/paginate';
import {
  DRIFT_FREQUENCIES,
  describeNotifications,
  formatDateTime,
  frequencyOptions,
  frequencyToBody,
  frequencyValue,
  parsePositive,
} from './monitoring.helpers';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'text-[12px] font-medium text-ink-600 dark:text-ink-300';

export function DriftAlertsPanel({ deploymentId }: { deploymentId: string }) {
  const settings = useQuery({
    queryKey: ['drift-settings', deploymentId],
    queryFn: () => driftAlertsApi.settings(deploymentId),
    enabled: !!deploymentId,
  });
  return (
    <div className="space-y-4">
      {settings.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(settings.error)}
        </p>
      )}
      {settings.isLoading && <p className="text-[13px] text-ink-500">Loading drift settings...</p>}
      {settings.data && (
        <ThresholdsCard
          key={settings.data.schedule_id ?? 'new'}
          deploymentId={deploymentId}
          settings={settings.data}
        />
      )}
      <DriftAlertList deploymentId={deploymentId} />
    </div>
  );
}

interface OverrideRow {
  feature: string;
  value: string;
}

function ThresholdsCard({
  deploymentId,
  settings,
}: {
  deploymentId: string;
  settings: DriftSettings;
}) {
  const qc = useQueryClient();
  const listId = useId();
  const [enabled, setEnabled] = useState(settings.schedule_id ? settings.enabled : true);
  const [frequency, setFrequency] = useState(
    frequencyValue(settings.interval_seconds, settings.cron, DRIFT_FREQUENCIES[0].value),
  );
  const [threshold, setThreshold] = useState(String(settings.psi_threshold));
  const [overrides, setOverrides] = useState<OverrideRow[]>(
    Object.entries(settings.feature_thresholds).map(([feature, v]) => ({
      feature,
      value: String(v),
    })),
  );
  const [minSamples, setMinSamples] = useState(String(settings.min_samples));
  const [referenceRows, setReferenceRows] = useState(String(settings.reference_rows));
  const [windowRows, setWindowRows] = useState(String(settings.window_rows));
  const [resolveAfter, setResolveAfter] = useState(String(settings.resolve_after));
  const [formError, setFormError] = useState<string | null>(null);
  const [checkNote, setCheckNote] = useState<string | null>(null);

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ['drift-settings', deploymentId] });
    void qc.invalidateQueries({ queryKey: ['drift-alerts'] });
    void qc.invalidateQueries({ queryKey: ['drift-reports', deploymentId] });
  };

  const save = useMutation({
    mutationFn: () => {
      const psi = parsePositive(threshold);
      if (psi == null) throw new Error('The PSI threshold must be a number greater than 0.');
      const feature_thresholds: Record<string, number> = {};
      for (const row of overrides) {
        const name = row.feature.trim();
        if (!name) continue;
        const v = parsePositive(row.value);
        if (v == null) throw new Error(`The threshold for "${name}" must be greater than 0.`);
        feature_thresholds[name] = v;
      }
      const ints = { minSamples, referenceRows, windowRows, resolveAfter };
      const parsed: Record<keyof typeof ints, number> = {
        minSamples: 0,
        referenceRows: 0,
        windowRows: 0,
        resolveAfter: 0,
      };
      for (const [key, raw] of Object.entries(ints) as [keyof typeof ints, string][]) {
        const n = parsePositive(raw);
        if (n == null || !Number.isInteger(n)) {
          throw new Error(
            'Values per feature, window sizes and clean checks must be whole numbers above 0.',
          );
        }
        parsed[key] = n;
      }
      if (parsed.minSamples > Math.min(parsed.referenceRows, parsed.windowRows)) {
        throw new Error(
          'Min. values per feature cannot exceed the reference or current window size: no feature would ever be scored.',
        );
      }
      return driftAlertsApi.saveSettings(deploymentId, {
        enabled,
        psi_threshold: psi,
        feature_thresholds,
        min_samples: parsed.minSamples,
        reference_rows: parsed.referenceRows,
        window_rows: parsed.windowRows,
        resolve_ratio: settings.resolve_ratio,
        resolve_after: parsed.resolveAfter,
        ...frequencyToBody(frequency),
      });
    },
    onMutate: () => setFormError(null),
    onSuccess: (data) => {
      qc.setQueryData(['drift-settings', deploymentId], data);
      invalidate();
    },
    onError: (err) => setFormError(errorMessage(err)),
  });

  const check = useMutation({
    mutationFn: () => driftAlertsApi.checkNow(deploymentId),
    onMutate: () => setCheckNote(null),
    onSuccess: (res) => {
      if (!res.report) setCheckNote(res.message ?? 'Not enough logged predictions yet.');
      else if (res.alert)
        setCheckNote(
          `Drift detected: ${res.alert.breached_features.length} feature(s) over threshold.`,
        );
      else setCheckNote('Report recorded. No feature is over its threshold.');
      invalidate();
    },
  });

  const featureNames = settings.features.map((f) => f.name);
  const lastRun = settings.last_run_at
    ? `Last scheduled check ${formatDateTime(settings.last_run_at)}${
        settings.last_status === 'error'
          ? ' failed'
          : settings.last_status === 'skipped'
            ? ' recorded nothing (too few values)'
            : ''
      }.`
    : 'No scheduled check has run yet.';

  return (
    <Card
      header={
        <>
          <Bell className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span>Drift thresholds</span>
          <InfoTooltip label="About drift thresholds">
            Each check compares recent predictions with a reference: the first predictions logged
            after this model went live (or its training data while there are too few), using the
            Population Stability Index (PSI) per feature. Features with fewer values than the
            minimum are not scored, and a check that scores no feature records nothing. Below
            about 500 values per side, random noise alone pushes PSI over 0.2 often enough to
            raise false alerts on models with many features. A feature above its threshold opens one alert per incident,
            which notifies the workspace webhooks (and email when configured); it resolves after
            the set number of consecutive checks with every feature well below its threshold.
            Common guidance: below 0.1 is stable, 0.1 to 0.2 is a moderate shift, above 0.2 is
            significant.
          </InfoTooltip>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label className="flex items-center gap-2.5 text-[13px] text-ink-800 dark:text-ink-100">
            <Switch
              checked={enabled}
              onChange={setEnabled}
              aria-label="Scheduled drift checks"
            />
            Scheduled checks
          </label>
          <span className="text-[12px] text-ink-500">{lastRun}</span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className={LABEL}>
            Frequency
            <Select
              className="mt-1"
              aria-label="Check frequency"
              options={frequencyOptions(DRIFT_FREQUENCIES, settings.interval_seconds, settings.cron)}
              value={frequency}
              onChange={setFrequency}
              disabled={!enabled}
            />
          </label>
          <label className={LABEL}>
            PSI threshold (all features)
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="decimal"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              aria-describedby={`${listId}-default`}
            />
            <span id={`${listId}-default`} className="mt-1 block font-normal text-ink-500">
              Default {settings.default_psi_threshold}
            </span>
          </label>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className={LABEL}>
            Min. values per feature
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={minSamples}
              onChange={(e) => setMinSamples(e.target.value)}
            />
          </label>
          <label className={LABEL}>
            Reference size (predictions)
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={referenceRows}
              onChange={(e) => setReferenceRows(e.target.value)}
            />
          </label>
          <label className={LABEL}>
            Current window (predictions)
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={windowRows}
              onChange={(e) => setWindowRows(e.target.value)}
            />
          </label>
          <label className={LABEL}>
            Clean checks to resolve
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={resolveAfter}
              onChange={(e) => setResolveAfter(e.target.value)}
            />
          </label>
        </div>

        <div>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <span className={LABEL}>Per-feature overrides</span>
            <Button
              variant="ghost"
              icon={Plus}
              onClick={() => setOverrides((rows) => [...rows, { feature: '', value: threshold }])}
            >
              Add override
            </Button>
          </div>
          {overrides.length === 0 ? (
            <p className="text-[12px] text-ink-500">
              Every feature uses the threshold above.
            </p>
          ) : (
            <ul className="space-y-2">
              {overrides.map((row, i) => (
                <li key={i} className="grid grid-cols-[1fr_96px_auto] items-center gap-2">
                  <input
                    className={INPUT}
                    list={`${listId}-features`}
                    placeholder="Feature name"
                    aria-label={`Override ${i + 1} feature`}
                    value={row.feature}
                    onChange={(e) =>
                      setOverrides((rows) =>
                        rows.map((r, j) => (j === i ? { ...r, feature: e.target.value } : r)),
                      )
                    }
                  />
                  <input
                    className={INPUT}
                    inputMode="decimal"
                    aria-label={`Override ${i + 1} threshold`}
                    value={row.value}
                    onChange={(e) =>
                      setOverrides((rows) =>
                        rows.map((r, j) => (j === i ? { ...r, value: e.target.value } : r)),
                      )
                    }
                  />
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={`Remove override ${i + 1}`}
                    onClick={() => setOverrides((rows) => rows.filter((_, j) => j !== i))}
                  />
                </li>
              ))}
            </ul>
          )}
          <datalist id={`${listId}-features`}>
            {featureNames.map((n) => (
              <option key={n} value={n} />
            ))}
          </datalist>
        </div>

        {settings.last_status === 'error' && settings.last_error && (
          <p className="text-[12px] text-danger-600 dark:text-danger-500">
            Last check error: {settings.last_error}
          </p>
        )}
        {formError && (
          <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
            {formError}
          </p>
        )}
        {check.error && (
          <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
            {errorMessage(check.error)}
          </p>
        )}
        {checkNote && (
          <p role="status" className="text-[12px] text-ink-600 dark:text-ink-300">
            {checkNote}
          </p>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2">
          <span className="mr-auto text-[12px] text-ink-500">
            Scoring starts after {settings.min_rows} one-row predictions since this model went
            live{settings.live_since ? ` (${formatDateTime(settings.live_since)})` : ''};{' '}
            {settings.logs_since_live} logged so far.
            {settings.features.some((f) => f.insufficient)
              ? ` ${settings.features.filter((f) => f.insufficient).length} feature(s) had too few values in the last report.`
              : ''}
          </span>
          <Button icon={RefreshCw} onClick={() => check.mutate()} disabled={check.isPending}>
            {check.isPending ? 'Checking...' : 'Check now'}
          </Button>
          <Button
            variant="primary"
            icon={Save}
            onClick={() => save.mutate()}
            disabled={save.isPending}
          >
            {save.isPending ? 'Saving...' : 'Save thresholds'}
          </Button>
        </div>
      </div>
    </Card>
  );
}

const STATUS_FILTERS = [
  { value: '', label: 'All statuses' },
  { value: 'open', label: 'Open' },
  { value: 'acknowledged', label: 'Acknowledged' },
  { value: 'resolved', label: 'Resolved' },
];

const STATUS_PILL: Record<DriftAlertStatus, { cls: string; label: string }> = {
  open: { cls: 'pill-danger', label: 'Open' },
  acknowledged: { cls: 'pill-warn', label: 'Acknowledged' },
  resolved: { cls: 'pill-success', label: 'Resolved' },
};

/** Paginated alert log for one deployment, or for a whole workspace. */
export function DriftAlertList({
  deploymentId,
  workspaceId,
}: {
  deploymentId?: string;
  workspaceId?: string;
}) {
  const qc = useQueryClient();
  const [status, setStatus] = useState('');
  const [pageRaw, setPage] = useState(0);
  const scope = deploymentId ?? workspaceId ?? '';
  const params = {
    status: (status || undefined) as DriftAlertStatus | undefined,
    limit: DEFAULT_PAGE_SIZE,
    offset: pageRaw * DEFAULT_PAGE_SIZE,
  };
  const alerts = useQuery({
    queryKey: ['drift-alerts', scope, status, pageRaw],
    queryFn: () =>
      deploymentId
        ? driftAlertsApi.list(deploymentId, params)
        : driftAlertsApi.listForWorkspace(workspaceId!, params),
    enabled: !!scope,
  });
  const ack = useMutation({
    mutationFn: (id: string) => driftAlertsApi.acknowledge(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['drift-alerts'] }),
  });

  const total = alerts.data?.total ?? 0;
  const page = clampPage(pageRaw, total);
  const items = alerts.data?.items ?? [];
  // The offset is server-side: when the list shrinks under the current page
  // (e.g. acknowledging the last open alert), step back to a page that exists.
  useEffect(() => {
    if (alerts.data && page !== pageRaw) setPage(page);
  }, [alerts.data, page, pageRaw]);

  return (
    <Card
      header={
        <>
          <span>Drift alerts</span>
          <span className="text-[12px] font-normal text-ink-500">{total} total</span>
          <Select
            className="ml-auto w-40"
            aria-label="Filter alerts by status"
            options={STATUS_FILTERS}
            value={status}
            onChange={(v) => {
              setStatus(v);
              setPage(0);
            }}
          />
        </>
      }
    >
      {alerts.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(alerts.error)}
        </p>
      )}
      {ack.error && (
        <p role="alert" className="text-[12px] text-danger-600 dark:text-danger-500">
          {errorMessage(ack.error)}
        </p>
      )}
      {alerts.isLoading && <p className="text-[13px] text-ink-500">Loading alerts...</p>}
      {alerts.data && items.length === 0 && (
        <EmptyState
          icon={BellOff}
          title={status ? 'No alerts with this status' : 'No drift alerts'}
          description="An alert opens when a feature's PSI goes above its threshold during a drift check."
        />
      )}
      {items.length > 0 && (
        <>
          <ul className="space-y-2">
            {items.map((a) => (
              <AlertRow
                key={a.id}
                alert={a}
                showDeployment={!deploymentId}
                acking={ack.isPending && ack.variables === a.id}
                onAck={() => ack.mutate(a.id)}
              />
            ))}
          </ul>
          <Pagination page={page} total={total} onPage={setPage} className="mt-3" />
        </>
      )}
    </Card>
  );
}

function AlertRow({
  alert,
  showDeployment,
  acking,
  onAck,
}: {
  alert: DriftAlert;
  showDeployment: boolean;
  acking: boolean;
  onAck: () => void;
}) {
  const pill = STATUS_PILL[alert.status];
  const shown = alert.breached_features.slice(0, 4);
  const more = alert.breached_features.length - shown.length;
  const notified = describeNotifications(alert.notifications);
  return (
    <li className="rounded-xl border border-[#ececef] p-3 dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className={pill.cls}>{pill.label}</span>
        {showDeployment && (
          <span className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">
            {alert.deployment_label ?? alert.deployment_id}
          </span>
        )}
        <span className="font-mono text-[12px] tabular-nums text-ink-700 dark:text-ink-200">
          Max PSI {alert.max_psi.toFixed(3)}
        </span>
        <span className="text-[12px] text-ink-500">
          {alert.occurrences === 1 ? 'Seen once' : `Seen ${alert.occurrences} times`}
        </span>
        {alert.status === 'open' && (
          <Button className="ml-auto" icon={Check} onClick={onAck} disabled={acking}>
            {acking ? 'Acknowledging...' : 'Acknowledge'}
          </Button>
        )}
      </div>
      <ul className="mt-2 flex flex-wrap gap-1.5" aria-label="Features over threshold">
        {shown.map((b) => (
          <li
            key={b.feature}
            className="rounded-md bg-ink-100 px-2 py-0.5 font-mono text-[11px] text-ink-700 dark:bg-ink-800 dark:text-ink-200"
          >
            {b.feature} {b.psi.toFixed(3)} &gt; {b.threshold}
          </li>
        ))}
        {more > 0 && <li className="px-1 text-[11px] text-ink-500">+{more} more</li>}
      </ul>
      <p className="mt-2 text-[12px] text-ink-500">
        First seen {formatDateTime(alert.first_seen_at)} · Last seen{' '}
        {formatDateTime(alert.last_seen_at)}
        {alert.resolved_at ? ` · Resolved ${formatDateTime(alert.resolved_at)}` : ''}
        {notified ? ` · ${notified}` : ''}
      </p>
    </li>
  );
}
