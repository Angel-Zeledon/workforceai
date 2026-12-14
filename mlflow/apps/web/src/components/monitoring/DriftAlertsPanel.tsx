/**
 * Drift alerting for one deployment (in-house or external): per-feature PSI
 * thresholds checked on a schedule, an on-demand check, and the alert log.
 * `DriftAlertList` is also used workspace-wide on the drift dashboard.
 */

import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/deploy/HelpLabel';
import { useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Bell, BellOff, Check, Plus, RefreshCw, Save, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { driftAlertsApi } from '@/api/endpoints';
import type { DriftAlert, DriftAlertStatus, DriftCheckResult, DriftSettings } from '@/api/types';
import type { TFunction } from 'i18next';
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
  DRIFT_FREQUENCIES,
  describeNotifications,
  formatDateTime,
  frequencyOptions,
  frequencyToBody,
  frequencyValue,
  parsePositive,
  presetOptions,
} from './monitoring.helpers';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
const LABEL = 'text-[12px] font-medium text-ink-600 dark:text-ink-300';

export function DriftAlertsPanel({
  deploymentId,
  canWrite = true,
  canAdmin = true,
}: {
  deploymentId: string;
  /** False for read-only workspace roles: Acknowledge is hidden. */
  canWrite?: boolean;
  /** False for non-admins: the API requires an admin to save thresholds or Check now. */
  canAdmin?: boolean;
}) {
  const { t } = useTranslation('monitoring');
  const settings = useQuery({
    queryKey: ['drift-settings', deploymentId],
    queryFn: () => driftAlertsApi.settings(deploymentId),
    enabled: !!deploymentId,
  });
  return (
    <div className="space-y-4">
      {settings.error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(settings.error)}
        </p>
      )}
      {settings.isLoading && <p className="text-[13px] text-ink-500">{t('alerts.loadingSettings')}</p>}
      {settings.data && (
        <ThresholdsCard
          key={settings.data.schedule_id ?? 'new'}
          deploymentId={deploymentId}
          settings={settings.data}
          canAdmin={canAdmin}
        />
      )}
      <DriftAlertList deploymentId={deploymentId} canWrite={canWrite} />
    </div>
  );
}

/** Sentence for a check that stored nothing: translated by code, English text as fallback. */
function checkMessage(t: TFunction<'monitoring'>, res: DriftCheckResult): string {
  const key = res.message_code ? `alerts.reasons.${res.message_code}` : null;
  if (key) {
    const text = t(key as 'alerts.reasons.drift_not_enough_logs', {
      ...(res.message_params ?? {}),
      defaultValue: '',
    });
    if (text) return text;
  }
  return res.message ?? t('alerts.notEnough');
}

interface OverrideRow {
  feature: string;
  value: string;
}

function ThresholdsCard({
  deploymentId,
  settings,
  canAdmin,
}: {
  deploymentId: string;
  settings: DriftSettings;
  canAdmin: boolean;
}) {
  const { t } = useTranslation('monitoring');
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
      if (psi == null) throw new Error(t('alerts.psiInvalid'));
      const feature_thresholds: Record<string, number> = {};
      for (const row of overrides) {
        const name = row.feature.trim();
        if (!name) continue;
        if (name in feature_thresholds) throw new Error(t('alerts.featureDuplicate', { name }));
        const v = parsePositive(row.value);
        if (v == null) throw new Error(t('alerts.featureThresholdInvalid', { name }));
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
          throw new Error(t('alerts.intsInvalid'));
        }
        parsed[key] = n;
      }
      if (parsed.minSamples > Math.min(parsed.referenceRows, parsed.windowRows)) {
        throw new Error(t('alerts.minSamplesTooHigh'));
      }
      return driftAlertsApi.saveSettings(deploymentId, {
        enabled,
        psi_threshold: psi,
        feature_thresholds,
        min_samples: parsed.minSamples,
        reference_rows: parsed.referenceRows,
        window_rows: parsed.windowRows,
        resolve_ratio: resolveRatio,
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
      if (!res.report) setCheckNote(checkMessage(t, res));
      else if (res.alert)
        setCheckNote(t('alerts.detected', { count: res.alert.breached_features.length }));
      else setCheckNote(t('alerts.recorded'));
      invalidate();
    },
  });

  // Read-only: an older API omits it, and the engine default is 0.8.
  const resolveRatio = settings.resolve_ratio ?? 0.8;
  const featureNames = settings.features.map((f) => f.name);
  const lastRun = settings.last_run_at
    ? t(
        settings.last_status === 'error'
          ? 'alerts.lastRunFailed'
          : settings.last_status === 'skipped'
            ? 'alerts.lastRunSkipped'
            : 'alerts.lastRun',
        { date: formatDateTime(settings.last_run_at) },
      )
    : t('alerts.noRunYet');
  const insufficient = settings.features.filter((f) => f.insufficient).length;
  const notMonitored = settings.features.filter((f) => f.not_monitored).length;

  return (
    <Card
      header={
        <>
          <Bell className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
          <span>{t('alerts.thresholdsTitle')}</span>
          <InfoTooltip label={t('alerts.aboutAria')}>{t('alerts.about')}</InfoTooltip>
        </>
      }
    >
      <fieldset disabled={!canAdmin} className="m-0 min-w-0 space-y-4 border-0 p-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1">
            <label className="flex items-center gap-2.5 text-[13px] text-ink-800 dark:text-ink-100">
            <Switch
              checked={enabled}
              onChange={setEnabled}
              aria-label={t('alerts.scheduledAria')}
            />
            {t('alerts.scheduled')}
          </label>
            <HelpTip id="deploy.scheduledChecks" />
          </div>
          <span className="text-[12px] text-ink-500">{lastRun}</span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          <HelpLabel help="deploy.checkFrequency" label={t('alerts.frequency')} className={LABEL}>
            <Select
              className="mt-1"
              aria-label={t('alerts.frequencyAria')}
              options={frequencyOptions(
                t,
                presetOptions(t, DRIFT_FREQUENCIES),
                settings.interval_seconds,
                settings.cron,
              )}
              value={frequency}
              onChange={setFrequency}
              disabled={!enabled}
            />
          </HelpLabel>
          <HelpLabel help="deploy.psiThreshold" label={t('alerts.psiLabel')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="decimal"
              value={threshold}
              onChange={(e) => setThreshold(e.target.value)}
              aria-describedby={`${listId}-default`}
            />
            <span id={`${listId}-default`} className="mt-1 block font-normal text-ink-500">
              {t('alerts.default', { value: settings.default_psi_threshold })}
            </span>
          </HelpLabel>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <HelpLabel help="deploy.minValues" label={t('alerts.minSamples')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={minSamples}
              onChange={(e) => setMinSamples(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="deploy.referenceWindow" label={t('alerts.referenceRows')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={referenceRows}
              onChange={(e) => setReferenceRows(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="deploy.currentWindow" label={t('alerts.windowRows')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={windowRows}
              onChange={(e) => setWindowRows(e.target.value)}
            />
          </HelpLabel>
          <HelpLabel help="deploy.resolveAfter" label={t('alerts.resolveAfter')} className={LABEL}>
            <input
              className={`mt-1 ${INPUT}`}
              inputMode="numeric"
              value={resolveAfter}
              onChange={(e) => setResolveAfter(e.target.value)}
            />
          </HelpLabel>
        </div>
        <p className="text-[12px] text-ink-500 dark:text-ink-400">
          {t('alerts.resolveHint', { percent: Math.round(resolveRatio * 100) })}
        </p>

        <div>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <span className={LABEL}><WithHelp id="deploy.featureOverrides">{t('alerts.overrides')}</WithHelp></span>
            <Button
              variant="ghost"
              icon={Plus}
              onClick={() => setOverrides((rows) => [...rows, { feature: '', value: threshold }])}
            >
              {t('alerts.addOverride')}
            </Button>
          </div>
          {overrides.length === 0 ? (
            <p className="text-[12px] text-ink-500">
              {t('alerts.noOverrides')}
            </p>
          ) : (
            <ul className="space-y-2">
              {overrides.map((row, i) => (
                <li key={i} className="grid grid-cols-[1fr_96px_auto] items-center gap-2">
                  <input
                    className={INPUT}
                    list={`${listId}-features`}
                    placeholder={t('alerts.featurePlaceholder')}
                    aria-label={t('alerts.overrideFeatureAria', { n: i + 1 })}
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
                    aria-label={t('alerts.overrideThresholdAria', { n: i + 1 })}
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
                    aria-label={t('alerts.removeOverrideAria', { n: i + 1 })}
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
          <p className="text-[12px] text-danger-700 dark:text-danger-500">
            {t('alerts.lastError', { error: settings.last_error })}
          </p>
        )}
        {formError && (
          <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
            {formError}
          </p>
        )}
        {check.error && (
          <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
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
            {settings.live_since
              ? t('alerts.scoringSince', {
                  min: settings.min_rows,
                  date: formatDateTime(settings.live_since),
                  logged: settings.logs_since_live,
                })
              : t('alerts.scoring', { min: settings.min_rows, logged: settings.logs_since_live })}
            {insufficient > 0 ? ` ${t('alerts.insufficient', { count: insufficient })}` : ''}
            {notMonitored > 0 ? ` ${t('alerts.notMonitored', { count: notMonitored })}` : ''}
          </span>
          {!canAdmin && (
            <span className="text-[12px] text-ink-500">{t('alerts.adminOnly')}</span>
          )}
          {canAdmin && (
            <>
              <Button icon={RefreshCw} onClick={() => check.mutate()} disabled={check.isPending}>
                {check.isPending ? t('alerts.checking') : t('alerts.checkNow')}
              </Button>
              <Button
                variant="primary"
                icon={Save}
                onClick={() => save.mutate()}
                disabled={save.isPending}
              >
                {save.isPending ? t('alerts.saving') : t('alerts.save')}
              </Button>
            </>
          )}
        </div>
      </fieldset>
    </Card>
  );
}

const STATUS_FILTERS = [
  { value: '', label: 'alerts.statusFilter.all' },
  { value: 'open', label: 'alerts.statusFilter.open' },
  { value: 'acknowledged', label: 'alerts.statusFilter.acknowledged' },
  { value: 'resolved', label: 'alerts.statusFilter.resolved' },
] as const;

const STATUS_PILL = {
  open: { tone: 'danger', label: 'alerts.statusFilter.open' },
  acknowledged: { tone: 'warn', label: 'alerts.statusFilter.acknowledged' },
  resolved: { tone: 'success', label: 'alerts.statusFilter.resolved' },
} as const satisfies Record<DriftAlertStatus, { tone: ChipTone; label: string }>;

/** Paginated alert log for one deployment, or for a whole workspace. */
export function DriftAlertList({
  deploymentId,
  workspaceId,
  canWrite = true,
}: {
  deploymentId?: string;
  workspaceId?: string;
  /** False for read-only workspace roles: Acknowledge is hidden. */
  canWrite?: boolean;
}) {
  const { t } = useTranslation('monitoring');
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
          <span>{t('alerts.listTitle')}</span>
          <span className="text-[12px] font-normal text-ink-500">
            {t('alerts.total', { n: formatInteger(total) })}
          </span>
          <Select
            className="ml-auto w-40"
            aria-label={t('alerts.filterAria')}
            options={STATUS_FILTERS.map((o) => ({ value: o.value, label: t(o.label) }))}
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
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(alerts.error)}
        </p>
      )}
      {ack.error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-500">
          {errorMessage(ack.error)}
        </p>
      )}
      {alerts.isLoading && <p className="text-[13px] text-ink-500">{t('alerts.loading')}</p>}
      {alerts.data && items.length === 0 && (
        <EmptyState
          icon={BellOff}
          title={status ? t('alerts.emptyFiltered') : t('alerts.empty')}
          description={t('alerts.emptyBody')}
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
                canWrite={canWrite}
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
  canWrite,
  acking,
  onAck,
}: {
  alert: DriftAlert;
  showDeployment: boolean;
  canWrite: boolean;
  acking: boolean;
  onAck: () => void;
}) {
  const { t } = useTranslation('monitoring');
  const pill = STATUS_PILL[alert.status];
  const shown = alert.breached_features.slice(0, 4);
  const more = alert.breached_features.length - shown.length;
  const notified = describeNotifications(t, alert.notifications);
  return (
    <li className="rounded-xl border border-[#ececef] p-3 dark:border-ink-800">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StatusChip tone={pill.tone}>{t(pill.label)}</StatusChip>
        {showDeployment && (
          <span className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">
            {alert.deployment_label ?? alert.deployment_id}
          </span>
        )}
        <span className="font-mono text-[12px] tabular-nums text-ink-700 dark:text-ink-200">
          {t('alerts.maxPsi', { value: formatFixed(alert.max_psi, 3) })}
        </span>
        <span className="text-[12px] text-ink-500">
          {alert.occurrences === 1
            ? t('alerts.seenOnce')
            : t('alerts.seenTimes', { n: formatInteger(alert.occurrences) })}
        </span>
        {canWrite && alert.status === 'open' && (
          <Button className="ml-auto" icon={Check} onClick={onAck} disabled={acking}>
            {acking ? t('alerts.acknowledging') : t('alerts.acknowledge')}
          </Button>
        )}
      </div>
      <ul className="mt-2 flex flex-wrap gap-1.5" aria-label={t('alerts.breachedAria')}>
        {shown.map((b) => (
          <li
            key={b.feature}
            className="rounded-md bg-ink-100 px-2 py-0.5 font-mono text-[11px] text-ink-700 dark:bg-ink-800 dark:text-ink-200"
          >
            {b.feature} {formatFixed(b.psi, 3)} &gt; {b.threshold}
          </li>
        ))}
        {more > 0 && <li className="px-1 text-[11px] text-ink-500">{t('alerts.more', { n: more })}</li>}
      </ul>
      <p className="mt-2 text-[12px] text-ink-500">
        {t('alerts.firstSeen', {
          first: formatDateTime(alert.first_seen_at),
          last: formatDateTime(alert.last_seen_at),
        })}
        {alert.resolved_at
          ? ` · ${t('alerts.resolvedAt', { date: formatDateTime(alert.resolved_at) })}`
          : ''}
        {notified ? ` · ${notified}` : ''}
      </p>
    </li>
  );
}
