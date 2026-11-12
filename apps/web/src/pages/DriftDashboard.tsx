/**
 * Drift Dashboard — `/workspaces/:wsId/drift`.
 *
 * Workspace-scoped drift monitoring. Lists existing drift reports
 * (from `driftApi.list`) with filters by deployment / time. Each row
 * expands to show feature-level PSI / KL / KS scores.
 *
 * The DriftReport schema already exists; this screen stitches the
 * existing card components into a real dashboard with searchable
 * filters and trend mini-charts.
 */

import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';

import { deploymentsApi, driftApi } from '../api/endpoints';
import type { DriftReportRead } from '../api/types';
import { DriftAlertList } from '@/components/monitoring/DriftAlertsPanel';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';

function severity(report: DriftReportRead): 'low' | 'medium' | 'high' {
  // Heuristic: count features with score > 0.25 (moderate drift threshold).
  const fd = report.feature_drift_json ?? {};
  const scores = Object.values(fd).map((v) => v.score ?? 0);
  const moderate = scores.filter((s) => s > 0.25).length;
  if (moderate >= 3) return 'high';
  if (moderate >= 1) return 'medium';
  return 'low';
}

function _features(report: DriftReportRead): Array<{ psi: number }> {
  const fd = report.feature_drift_json ?? {};
  return Object.values(fd).map((v) => ({ psi: v.score ?? 0 }));
}

function SeverityBadge({ s }: { s: 'low' | 'medium' | 'high' }) {
  const cls = { low: 'pill-success', medium: 'pill-warn', high: 'pill-danger' }[s];
  return <span className={`${cls} uppercase`}>{s}</span>;
}

export function DriftDashboard() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [q, setQ] = useState('');
  const [filterSev, setFilterSev] = useState<'all' | 'low' | 'medium' | 'high'>('all');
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

  return (
    <div className="space-y-5">
      <PageHeader
        title="Drift monitoring"
        subtitle="Distribution shifts across deployed pipelines. Sorted by recency."
        breadcrumb={
          <nav>
            <Link
              to={`/workspaces/${wsId}/home`}
              className="hover:text-ink-900 dark:hover:text-ink-50"
            >
              Workspace
            </Link>{' '}
            / Drift dashboard
          </nav>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { label: 'Total reports', value: counts.total, tone: 'text-ink-900 dark:text-ink-50' },
          { label: 'High severity', value: counts.high, tone: 'text-danger-600 dark:text-danger-500' },
          { label: 'Medium', value: counts.medium, tone: 'text-warn-600 dark:text-warn-500' },
          { label: 'Low / clean', value: counts.low, tone: 'text-success-600 dark:text-success-500' },
        ].map((t) => (
          <div key={t.label} className="card-tight">
            <div className="text-[11px] font-medium uppercase tracking-wider text-ink-500">
              {t.label}
            </div>
            <div className={`mt-1 text-2xl font-bold tabular-nums ${t.tone}`}>{t.value}</div>
          </div>
        ))}
      </div>

      <DriftAlertList workspaceId={wsId} />

      <div className="card">
        <div className="mb-3 flex flex-wrap items-center gap-3">
          <input
            placeholder="Filter by deployment / id…"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(0);
            }}
            className="input min-w-[220px] flex-1"
          />
          <select
            value={filterSev}
            onChange={(e) => {
              setFilterSev(e.target.value as typeof filterSev);
              setPage(0);
            }}
            className="input w-auto"
          >
            <option value="all">All severities</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>

        {reports.isLoading ? (
          <div className="text-[13px] text-ink-500">Loading…</div>
        ) : filtered.length === 0 ? (
          <div className="p-6 text-center text-[13px] text-ink-500">
            No drift reports match the current filter.
          </div>
        ) : (
          <>
            <div className="max-h-[60vh] overflow-auto">
              <table className="w-full border-collapse text-[13px]">
                <thead className="sticky top-0 bg-white dark:bg-ink-900">
                  <tr className="text-left text-[11px] uppercase text-ink-500">
                    <th className="px-3 py-2">Severity</th>
                    <th className="px-3 py-2">Deployment</th>
                    <th className="px-3 py-2">Date</th>
                    <th className="px-3 py-2">Drifted features</th>
                    <th className="px-3 py-2">Avg PSI</th>
                  </tr>
                </thead>
                <tbody>
                  {paginate(filtered, page).map((r) => {
                    const features = _features(r);
                    const avgPsi = features.length
                      ? features.reduce((a, b) => a + b.psi, 0) / features.length
                      : 0;
                    const drifted = features.filter((f) => f.psi > 0.1).length;
                    return (
                      <tr key={r.id} className="border-t border-ink-200 dark:border-ink-800">
                        <td className="px-3 py-2.5">
                          <SeverityBadge s={severity(r)} />
                        </td>
                        <td className="px-3 py-2.5">
                          {deploymentName[r.deployment_id ?? ''] ?? '—'}
                        </td>
                        <td className="px-3 py-2.5 text-ink-500">
                          {new Date(r.created_at).toLocaleString()}
                        </td>
                        <td className="px-3 py-2.5">
                          {drifted} / {features.length}
                        </td>
                        <td className="px-3 py-2.5 tabular-nums">{avgPsi.toFixed(3)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <Pagination page={page} total={filtered.length} onPage={setPage} className="mt-3" />
          </>
        )}
      </div>
    </div>
  );
}
