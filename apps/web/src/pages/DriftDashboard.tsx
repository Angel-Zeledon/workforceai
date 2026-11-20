/**
 * Drift Dashboard — `/workspaces/:wsId/drift`.
 *
 * Workspace-scoped drift monitoring: severity counts, the T24 drift alert
 * list, and the drift reports (from `driftApi.list`) filtered by text and
 * severity. Every number is computed from the reports the API returns.
 */

import { useMemo, useState } from 'react';
import { useQueries, useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import {
  Activity,
  EyeOff,
  FileBarChart,
  Search,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react';

import { deploymentsApi, driftApi } from '@/api/endpoints';
import type { DriftKind, DriftReportRead } from '@/api/types';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { DriftAlertList } from '@/components/monitoring/DriftAlertsPanel';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { clampPage, paginate } from '@/components/ui/paginate';
import { formatDateTime, formatFixed } from '@/i18n/format';

type Severity = 'low' | 'medium' | 'high' | 'unmonitored';

/** Kinds that carry a placeholder score of 0, not a measurement. */
const UNSCORED_KINDS: ReadonlySet<DriftKind> = new Set(['insufficient_data', 'not_monitored']);

/** Scores of the features that were actually measured. */
function scoredValues(report: DriftReportRead): number[] {
  return Object.values(report.feature_drift_json ?? {})
    .filter((v) => !UNSCORED_KINDS.has(v.kind))
    .map((v) => v.score ?? 0);
}

function severity(report: DriftReportRead): Severity {
  // Nothing measured and something not monitored: "Low" would claim stability.
  const kinds = Object.values(report.feature_drift_json ?? {});
  if (kinds.length > 0 && kinds.every((v) => v.kind === 'not_monitored')) return 'unmonitored';
  // Heuristic: count features with score > 0.25 (moderate drift threshold).
  const moderate = scoredValues(report).filter((s) => s > 0.25).length;
  if (moderate >= 3) return 'high';
  if (moderate >= 1) return 'medium';
  return 'low';
}

function summarise(r: DriftReportRead): {
  drifted: number;
  total: number;
  avgPsi: number;
  notMonitored: number;
} {
  const psi = scoredValues(r);
  const avgPsi = psi.length ? psi.reduce((a, b) => a + b, 0) / psi.length : 0;
  const notMonitored = Object.values(r.feature_drift_json ?? {}).filter(
    (v) => v.kind === 'not_monitored',
  ).length;
  return { drifted: psi.filter((p) => p > 0.1).length, total: psi.length, avgPsi, notMonitored };
}

const SEVERITY_TONE: Record<Severity, ChipTone> = {
  low: 'success',
  medium: 'warn',
  high: 'danger',
  unmonitored: 'neutral',
};
/** Same icons as the severity tiles, so the badge never relies on colour alone. */
const SEVERITY_ICON: Record<Severity, LucideIcon> = {
  low: ShieldCheck,
  medium: TriangleAlert,
  high: ShieldAlert,
  unmonitored: EyeOff,
};
const SEVERITY_LABEL = {
  low: 'dashboard.severity.low',
  medium: 'dashboard.severity.medium',
  high: 'dashboard.severity.high',
  unmonitored: 'dashboard.severity.unmonitored',
} as const satisfies Record<Severity, string>;

function SeverityBadge({ s }: { s: Severity }) {
  const { t } = useTranslation('monitoring');
  return (
    <StatusChip tone={SEVERITY_TONE[s]} icon={SEVERITY_ICON[s]} className="shrink-0">
      {t(SEVERITY_LABEL[s])}
    </StatusChip>
  );
}

export function DriftDashboard() {
  const { t } = useTranslation('monitoring');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [q, setQ] = useState('');
  const [filterSev, setFilterSev] = useState<'all' | Severity>('all');
  const [pageRaw, setPage] = useState(0);

  const deployments = useQuery({
    queryKey: ['deployments', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
  });

  // The API lists drift reports per deployment (there is no workspace-wide
  // endpoint), so fetch one list for each deployment of the workspace.
  const deploymentIds = useMemo(() => (deployments.data ?? []).map((d) => d.id), [deployments.data]);
  const reportQueries = useQueries({
    queries: deploymentIds.map((id) => ({
      queryKey: ['drift-reports', id],
      queryFn: () => driftApi.list(id),
    })),
  });
  const reportsData = useMemo(
    () =>
      reportQueries
        .flatMap((q) => q.data ?? [])
        .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    // `reportQueries` is a new array on every render; its data identities are stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [reportQueries.map((q) => q.data)],
  );
  const reports = {
    data: reportsData,
    isLoading: deployments.isLoading || reportQueries.some((q) => q.isLoading),
    error: deployments.error ?? reportQueries.find((q) => q.error)?.error ?? null,
  };

  const deploymentName = useMemo(() => {
    const map: Record<string, string> = {};
    for (const d of deployments.data ?? []) map[d.id] = d.endpoint_slug ?? d.id.slice(0, 8);
    return map;
  }, [deployments.data]);

  const filtered = useMemo(() => {
    const all = reports.data ?? [];
    return all
      .filter((r) => (filterSev === 'all' ? true : severity(r) === filterSev))
      .filter((r) => {
        if (!q) return true;
        const slug = deploymentName[r.deployment_id ?? ''] ?? '';
        return (slug + r.id).toLowerCase().includes(q.toLowerCase());
      });
  }, [reports.data, filterSev, q, deploymentName]);

  const page = clampPage(pageRaw, filtered.length);

  const counts = useMemo(() => {
    const all = reports.data ?? [];
    return {
      total: all.length,
      high: all.filter((r) => severity(r) === 'high').length,
      medium: all.filter((r) => severity(r) === 'medium').length,
      low: all.filter((r) => severity(r) === 'low').length,
    };
  }, [reports.data]);

  const tiles = [
    { label: t('dashboard.tiles.reports'), value: counts.total, icon: FileBarChart, tone: 'text-ink-900 dark:text-ink-50' },
    { label: t('dashboard.tiles.high'), value: counts.high, icon: ShieldAlert, tone: 'text-danger-700 dark:text-danger-400' },
    { label: t('dashboard.tiles.medium'), value: counts.medium, icon: TriangleAlert, tone: 'text-warn-700 dark:text-warn-400' },
    { label: t('dashboard.tiles.low'), value: counts.low, icon: ShieldCheck, tone: 'text-success-700 dark:text-success-400' },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('dashboard.title')}
        subtitle={t('dashboard.subtitle')}
        breadcrumb={
          <nav aria-label={t('dashboard.breadcrumbAria')}>
            <Link
              to={`/workspaces/${wsId}/home`}
              className="hover:text-ink-900 dark:hover:text-ink-50"
            >
              {t('dashboard.breadcrumbWorkspace')}
            </Link>
            <span className="mx-1" aria-hidden>
              /
            </span>
            {t('dashboard.breadcrumbDrift')}
          </nav>
        }
      />

      <dl className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {tiles.map((tile) => (
          <div
            key={tile.label}
            className="rounded-xl border border-[#ececef] bg-white px-3 py-2.5 dark:border-ink-800 dark:bg-ink-900"
          >
            <dt className="flex items-center gap-1.5 text-[11.5px] font-medium text-ink-500 dark:text-ink-400">
              <tile.icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
              {tile.label}
            </dt>
            <dd className={`mt-0.5 text-lg font-semibold tabular-nums ${tile.tone}`}>
              {reports.isLoading ? '-' : tile.value}
            </dd>
          </div>
        ))}
      </dl>

      <DriftAlertList workspaceId={wsId} />

      <Card
        header={
          <>
            <Activity className="h-4 w-4 text-ink-500" aria-hidden />
            <span>{t('dashboard.reportsTitle')}</span>
            <InfoTooltip label={t('dashboard.aboutAria')}>{t('dashboard.about')}</InfoTooltip>
          </>
        }
      >
        <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center">
          <label className="relative block min-w-0 flex-1">
            <span className="sr-only">{t('dashboard.filterLabel')}</span>
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400"
              aria-hidden
            />
            <input
              placeholder={t('dashboard.filterPlaceholder')}
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(0);
              }}
              className="input w-full pl-8"
            />
          </label>
          <SegmentedControl
            aria-label={t('dashboard.severityAria')}
            value={filterSev}
            onChange={(v) => {
              setFilterSev(v);
              setPage(0);
            }}
            options={[
              { value: 'all', label: t('dashboard.severity.all') },
              { value: 'high', label: t('dashboard.severity.high') },
              { value: 'medium', label: t('dashboard.severity.medium') },
              { value: 'low', label: t('dashboard.severity.low') },
              { value: 'unmonitored', label: t('dashboard.severity.unmonitored') },
            ]}
            className="sm:w-72"
          />
        </div>

        {reports.isLoading ? (
          <p className="text-[13px] text-ink-500">{t('states.loading', { ns: 'common' })}</p>
        ) : reports.error ? (
          <p className="error">{t('dashboard.loadError')}</p>
        ) : filtered.length === 0 ? (
          <p className="px-3 py-6 text-center text-[13px] text-ink-500">
            {(reports.data ?? []).length === 0
              ? t('dashboard.emptyNone')
              : t('dashboard.emptyFiltered')}
          </p>
        ) : (
          <>
            {/* Phones: stacked rows instead of a wide table. */}
            <ul
              className="divide-y divide-[#f1f1f3] sm:hidden dark:divide-ink-800"
              aria-label={t('dashboard.listAria')}
            >
              {paginate(filtered, page).map((r) => {
                const s = summarise(r);
                return (
                  <li key={r.id} className="flex items-center gap-3 py-2.5">
                    <SeverityBadge s={severity(r)} />
                    <div className="min-w-0 flex-1">
                      <DeploymentLink
                        id={r.deployment_id}
                        name={deploymentName[r.deployment_id ?? '']}
                      />
                      <p className="text-[12px] text-ink-500">
                        {t('dashboard.rowSummary', {
                          date: formatDateTime(r.created_at),
                          drifted: s.drifted,
                          total: s.total,
                        })}
                        {s.notMonitored > 0
                          ? ` · ${t('dashboard.notMonitored', { count: s.notMonitored })}`
                          : ''}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ul>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full border-collapse text-[13px]">
                <thead>
                  <tr className="text-left text-[11.5px] text-ink-500">
                    <th className="px-3 py-2 font-medium">{t('dashboard.colSeverity')}</th>
                    <th className="px-3 py-2 font-medium">{t('dashboard.colDeployment')}</th>
                    <th className="px-3 py-2 font-medium">{t('dashboard.colDate')}</th>
                    <th className="px-3 py-2 font-medium">{t('dashboard.colDrifted')}</th>
                    <th className="px-3 py-2 text-right font-medium">{t('dashboard.colAvgPsi')}</th>
                  </tr>
                </thead>
                <tbody className="text-ink-800 dark:text-ink-100">
                  {paginate(filtered, page).map((r) => {
                    const s = summarise(r);
                    return (
                      <tr key={r.id} className="border-t border-[#f1f1f3] dark:border-ink-800">
                        <td className="px-3 py-2">
                          <SeverityBadge s={severity(r)} />
                        </td>
                        <td className="px-3 py-2">
                          <DeploymentLink
                            id={r.deployment_id}
                            name={deploymentName[r.deployment_id ?? '']}
                          />
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 text-ink-500">
                          {formatDateTime(r.created_at)}
                        </td>
                        <td className="px-3 py-2 tabular-nums">
                          {s.drifted} / {s.total}
                          {s.notMonitored > 0 && (
                            <span
                              className="ml-2 text-[12px] text-ink-500 dark:text-ink-400"
                              title={t('dashboard.notMonitoredHint')}
                            >
                              {t('dashboard.notMonitored', { count: s.notMonitored })}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[12.5px] tabular-nums">
                          {s.total ? formatFixed(s.avgPsi, 3) : '-'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Pagination page={page} total={filtered.length} onPage={setPage} className="mt-3" />
          </>
        )}
      </Card>
    </div>
  );
}

function DeploymentLink({ id, name }: { id: string | null | undefined; name: string | undefined }) {
  if (!id) return <span className="text-ink-500">-</span>;
  return (
    <Link
      to={`/deployments/${id}`}
      className="block truncate font-mono text-[12.5px] text-accent-600 hover:underline dark:text-accent-400"
    >
      {name ?? id.slice(0, 8)}
    </Link>
  );
}
