/**
 * Drift Dashboard — `/workspaces/:wsId/drift`.
 *
 * Workspace-scoped drift monitoring: severity counts, the T24 drift alert
 * list, and the drift reports (from `driftApi.list`) filtered by text and
 * severity. Every number is computed from the reports the API returns.
 */

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import {
  Activity,
  FileBarChart,
  Search,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react';

import { errorMessage } from '@/api/client';
import { deploymentsApi, driftApi } from '@/api/endpoints';
import type { DriftReportRead } from '@/api/types';
import { DriftAlertList } from '@/components/monitoring/DriftAlertsPanel';
import { Card } from '@/components/ui/Card';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { clampPage, paginate } from '@/components/ui/paginate';

type Severity = 'low' | 'medium' | 'high';

function severity(report: DriftReportRead): Severity {
  // Heuristic: count features with score > 0.25 (moderate drift threshold).
  const fd = report.feature_drift_json ?? {};
  const scores = Object.values(fd).map((v) => v.score ?? 0);
  const moderate = scores.filter((s) => s > 0.25).length;
  if (moderate >= 3) return 'high';
  if (moderate >= 1) return 'medium';
  return 'low';
}

function summarise(r: DriftReportRead): { drifted: number; total: number; avgPsi: number } {
  const psi = Object.values(r.feature_drift_json ?? {}).map((v) => v.score ?? 0);
  const avgPsi = psi.length ? psi.reduce((a, b) => a + b, 0) / psi.length : 0;
  return { drifted: psi.filter((p) => p > 0.1).length, total: psi.length, avgPsi };
}

const SEVERITY_PILL: Record<Severity, string> = {
  low: 'pill-success',
  medium: 'pill-warn',
  high: 'pill-danger',
};
const SEVERITY_LABEL: Record<Severity, string> = { low: 'Low', medium: 'Medium', high: 'High' };

function SeverityBadge({ s }: { s: Severity }) {
  return <span className={`${SEVERITY_PILL[s]} shrink-0`}>{SEVERITY_LABEL[s]}</span>;
}

export function DriftDashboard() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [q, setQ] = useState('');
  const [filterSev, setFilterSev] = useState<'all' | Severity>('all');
  const [pageRaw, setPage] = useState(0);

  const deployments = useQuery({
    queryKey: ['deployments', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
  });

  const reports = useQuery({
    queryKey: ['drift-reports', wsId],
    queryFn: () => driftApi.list(wsId),
    enabled: !!wsId,
  });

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
    { label: 'Reports', value: counts.total, icon: FileBarChart, tone: 'text-ink-900 dark:text-ink-50' },
    { label: 'High drift', value: counts.high, icon: ShieldAlert, tone: 'text-danger-600 dark:text-danger-500' },
    { label: 'Medium drift', value: counts.medium, icon: TriangleAlert, tone: 'text-warn-600 dark:text-warn-500' },
    { label: 'Low or none', value: counts.low, icon: ShieldCheck, tone: 'text-success-600 dark:text-success-500' },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title="Drift monitoring"
        subtitle="How far live data has moved away from the data each model was trained on."
        breadcrumb={
          <nav aria-label="Breadcrumb">
            <Link
              to={`/workspaces/${wsId}/home`}
              className="hover:text-ink-900 dark:hover:text-ink-50"
            >
              Workspace
            </Link>
            <span className="mx-1" aria-hidden>
              /
            </span>
            Drift
          </nav>
        }
      />

      <dl className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {tiles.map((t) => (
          <div
            key={t.label}
            className="rounded-xl border border-[#ececef] bg-white px-3 py-2.5 dark:border-ink-800 dark:bg-ink-900"
          >
            <dt className="flex items-center gap-1.5 text-[11.5px] font-medium text-ink-500">
              <t.icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
              {t.label}
            </dt>
            <dd className={`mt-0.5 text-lg font-semibold tabular-nums ${t.tone}`}>
              {reports.isLoading ? '-' : t.value}
            </dd>
          </div>
        ))}
      </dl>

      <DriftAlertList workspaceId={wsId} />

      <Card
        header={
          <>
            <Activity className="h-4 w-4 text-ink-500" aria-hidden />
            <span>Drift reports</span>
            <InfoTooltip label="About drift severity">
              Each report compares recent predictions with the training data, feature by feature,
              using PSI (population stability index). A feature counts as drifted above 0.1. A
              report is medium when at least one feature is above 0.25, and high when three or
              more are.
            </InfoTooltip>
          </>
        }
      >
        <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center">
          <label className="relative block min-w-0 flex-1">
            <span className="sr-only">Filter reports</span>
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-400"
              aria-hidden
            />
            <input
              placeholder="Filter by deployment or report id"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setPage(0);
              }}
              className="input w-full pl-8"
            />
          </label>
          <SegmentedControl
            aria-label="Severity"
            value={filterSev}
            onChange={(v) => {
              setFilterSev(v);
              setPage(0);
            }}
            options={[
              { value: 'all', label: 'All' },
              { value: 'high', label: 'High' },
              { value: 'medium', label: 'Medium' },
              { value: 'low', label: 'Low' },
            ]}
            className="sm:w-72"
          />
        </div>

        {reports.isLoading ? (
          <p className="text-[13px] text-ink-500">Loading...</p>
        ) : reports.error ? (
          <p className="error">{errorMessage(reports.error)}</p>
        ) : filtered.length === 0 ? (
          <p className="px-3 py-6 text-center text-[13px] text-ink-500">
            {(reports.data ?? []).length === 0
              ? 'No drift reports yet. They appear once a deployment has enough live predictions to compare.'
              : 'No drift reports match the current filter.'}
          </p>
        ) : (
          <>
            {/* Phones: stacked rows instead of a wide table. */}
            <ul
              className="divide-y divide-[#f1f1f3] sm:hidden dark:divide-ink-800"
              aria-label="Drift reports"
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
                        {new Date(r.created_at).toLocaleString()} · {s.drifted} of {s.total}{' '}
                        features drifted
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
                    <th className="px-3 py-2 font-medium">Severity</th>
                    <th className="px-3 py-2 font-medium">Deployment</th>
                    <th className="px-3 py-2 font-medium">Date</th>
                    <th className="px-3 py-2 font-medium">Drifted features</th>
                    <th className="px-3 py-2 text-right font-medium">Avg PSI</th>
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
                          {new Date(r.created_at).toLocaleString()}
                        </td>
                        <td className="px-3 py-2 tabular-nums">
                          {s.drifted} / {s.total}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[12.5px] tabular-nums">
                          {s.total ? s.avgPsi.toFixed(3) : '-'}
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
