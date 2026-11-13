/**
 * /workspaces/:wsId/deployments — workspace-level deployments list.
 *
 * Shows every active / paused / archived deployment in the workspace, with
 * at-a-glance p50 / p95 latency, inference count, and error count.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { deploymentsApi, workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { ChevronRight, Rocket } from 'lucide-react';
import { authLabel, formatLatency, statusLabel, statusPill } from '@/components/deploy/deploymentStatus';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';

const TH = 'px-3.5 py-2 text-left text-[11.5px] font-medium';

export function Deployments() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [rawPage, setPage] = useState(0);

  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
  const deployments = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId,
    // Latency metrics update on every /predict; a 5 s poll keeps them alive-ish.
    refetchInterval: 5000,
  });
  const page = clampPage(rawPage, deployments.data?.length ?? 0);

  return (
    <div className="space-y-5">
      <PageHeader
        breadcrumb={
          <>
            <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
              Workspaces
            </Link>
            <span className="mx-1" aria-hidden>/</span>
            <Link to={`/workspaces/${wsId}`} className="hover:text-ink-900 dark:hover:text-ink-50">
              {ws.data?.name ?? '...'}
            </Link>
          </>
        }
        title="Deployments"
        subtitle="Live prediction endpoints. Open one to test it, run a batch file or watch drift."
      />

      {deployments.isLoading && <p className="hint">Loading...</p>}
      {deployments.error && <p className="error">{errorMessage(deployments.error)}</p>}

      {deployments.data && deployments.data.length === 0 && (
        <EmptyState
          icon={Rocket}
          title="No deployments yet"
          description="Deploy a registered model version to get a live prediction endpoint."
          action={{ label: 'Open model registry', to: `/workspaces/${wsId}/models` }}
        />
      )}

      {deployments.data && deployments.data.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
          {/* Phones: one compact row per deployment. */}
          <ul className="divide-y divide-[#f1f1f3] sm:hidden dark:divide-ink-800" aria-label="Deployments">
            {paginate(deployments.data, page).map((d) => (
              <li key={d.id}>
                <Link
                  to={`/deployments/${d.id}`}
                  className="flex items-center gap-3 px-3.5 py-3 hover:bg-ink-50 dark:hover:bg-ink-800/40"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-mono text-[13px] text-accent-600 dark:text-accent-400">
                        {d.endpoint_slug}
                      </span>
                      <span className={`${statusPill(d.status)} shrink-0`}>{statusLabel(d.status)}</span>
                    </div>
                    <p className="mt-0.5 text-[12px] text-ink-500">
                      {d.inference_count.toLocaleString()} predictions
                      {d.error_count > 0 && (
                        <span className="text-danger-600 dark:text-danger-500">
                          {' '}
                          · {d.error_count.toLocaleString()} errors
                        </span>
                      )}
                      {' '}· p95 {formatLatency(d.p95_latency_ms)}
                    </p>
                  </div>
                  <ChevronRight className="h-4 w-4 shrink-0 text-ink-400" aria-hidden />
                </Link>
              </li>
            ))}
          </ul>

          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full text-[13px]">
              <thead className="border-b border-[#ececef] text-ink-500 dark:border-ink-800">
                <tr>
                  <th className={TH}>Endpoint</th>
                  <th className={TH}>Status</th>
                  <th className={TH}>Access</th>
                  <th className={`${TH} text-right`}>Predictions</th>
                  <th className={`${TH} text-right`}>Errors</th>
                  <th className={`${TH} text-right`}>p50</th>
                  <th className={`${TH} text-right`}>p95</th>
                  <th className={TH}>Last prediction</th>
                </tr>
              </thead>
              <tbody className="text-ink-800 dark:text-ink-100">
                {paginate(deployments.data, page).map((d) => (
                  <tr
                    key={d.id}
                    className="border-t border-[#f1f1f3] transition-colors first:border-t-0 hover:bg-ink-50 dark:border-ink-800 dark:hover:bg-ink-800/40"
                  >
                    <td className="px-3.5 py-2">
                      <Link
                        to={`/deployments/${d.id}`}
                        className="font-mono text-[12.5px] text-accent-600 hover:underline dark:text-accent-400"
                      >
                        {d.endpoint_slug}
                      </Link>
                    </td>
                    <td className="px-3.5 py-2">
                      <span className={statusPill(d.status)}>{statusLabel(d.status)}</span>
                    </td>
                    <td className="px-3.5 py-2 text-[12.5px] text-ink-600 dark:text-ink-300">
                      {authLabel(d.auth_mode)}
                    </td>
                    <td className="px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums">
                      {d.inference_count.toLocaleString()}
                    </td>
                    <td
                      className={`px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums ${
                        d.error_count > 0 ? 'font-medium text-danger-600 dark:text-danger-500' : ''
                      }`}
                    >
                      {d.error_count.toLocaleString()}
                    </td>
                    <td className="px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums">
                      {formatLatency(d.p50_latency_ms)}
                    </td>
                    <td className="px-3.5 py-2 text-right font-mono text-[12.5px] tabular-nums">
                      {formatLatency(d.p95_latency_ms)}
                    </td>
                    <td className="whitespace-nowrap px-3.5 py-2 text-[12.5px] text-ink-500">
                      {d.last_inference_at ? new Date(d.last_inference_at).toLocaleString() : '-'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pagination
            page={page}
            total={deployments.data.length}
            onPage={setPage}
            className="border-t border-[#f1f1f3] px-3.5 py-2 dark:border-ink-800"
          />
        </div>
      )}
    </div>
  );
}
