/**
 * /deployments/:deploymentId — single deployment view.
 *
 * Layout:
 *  - Header: slug + status + auth mode + short metadata.
 *  - Left: live metrics (inference count, errors, p50/p95, last hit) + the
 *    PredictTester for hitting the endpoint interactively.
 *  - Right: sticky actions (delete for v1; pause / rollback later).
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { deploymentsApi, pipelinesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { DeploymentVersionsCard } from '@/components/DeploymentVersionsCard';
import { DriftReportsCard } from '@/components/DriftReportsCard';
import { DriftAlertsPanel } from '@/components/monitoring/DriftAlertsPanel';
import { RetrainingPanel } from '@/components/monitoring/RetrainingPanel';
import { PredictionLogsCard } from '@/components/PredictionLogsCard';
import { PredictTester } from '@/components/PredictTester';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';

const STATUS_TONE: Record<string, string> = {
  active: 'text-success-500',
  paused: 'text-warn-500',
  archived: 'text-ink-500',
};

export function DeploymentDetail() {
  const { deploymentId = '' } = useParams<{ deploymentId: string }>();
  const nav = useNavigate();
  const [depTab, setDepTab] = useState<
    'test' | 'versions' | 'predictions' | 'drift' | 'retraining'
  >('test');
  const qc = useQueryClient();

  const deployment = useQuery({
    queryKey: ['deployments', deploymentId],
    queryFn: () => deploymentsApi.get(deploymentId),
    enabled: !!deploymentId,
    refetchInterval: 3000, // keep metrics counters live
  });
  const pipeline = useQuery({
    queryKey: ['pipelines', deployment.data?.pipeline_id],
    queryFn: () => pipelinesApi.get(deployment.data!.pipeline_id!),
    enabled: !!deployment.data?.pipeline_id,
  });

  const remove = useMutation({
    mutationFn: () => deploymentsApi.remove(deploymentId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['deployments'] });
      if (deployment.data?.workspace_id) {
        nav(`/workspaces/${deployment.data.workspace_id}/deployments`, {
          replace: true,
        });
      } else {
        nav('/', { replace: true });
      }
    },
  });

  const d = deployment.data;

  return (
    <div className="space-y-8">
      <PageHeader
        title={<span className="font-mono">{d?.endpoint_slug ?? 'Loading…'}</span>}
        subtitle={
          d ? (
            <>
                <span className={STATUS_TONE[d.status] ?? ''}>{d.status}</span>
                {' · '}
                <span className="font-mono">{d.auth_mode}</span>
                {pipeline.data && (
                  <>
                    {' · model '}
                    <Link
                      to={
                        pipeline.data.registered_model_id
                          ? `/workspaces/${d.workspace_id}/models/${pipeline.data.registered_model_id}`
                          : `/workspaces/${d.workspace_id}/models`
                      }
                      className="text-accent-600 hover:underline"
                    >
                      {pipeline.data.name}
                    </Link>
                  </>
                )}
            </>
          ) : undefined
        }
        breadcrumb={
          <>
            <BackButton />
            <nav className="text-xs text-ink-500">
          <Link to="/" className="hover:text-ink-900">
            Workspaces
          </Link>
          <span className="mx-1">/</span>
          {d ? (
            <>
              <Link
                to={`/workspaces/${d.workspace_id}/deployments`}
                className="hover:text-ink-900"
              >
                Deployments
              </Link>
              <span className="mx-1">/</span>
            </>
          ) : null}
          <span className="font-mono">{d?.endpoint_slug ?? '…'}</span>
        </nav>
          </>
        }
        actions={
          <button
            className="btn-danger"
            onClick={() => {
              if (
                window.confirm(
                  `Delete deployment "${d?.endpoint_slug}"? The underlying pipeline is not deleted.`,
                )
              ) {
                remove.mutate();
              }
            }}
            disabled={!d || remove.isPending}
          >
            {remove.isPending ? 'Deleting…' : 'Delete'}
          </button>
        }
      />
      {deployment.error && <p className="error">{errorMessage(deployment.error)}</p>}
      {remove.error && <p className="error">{errorMessage(remove.error)}</p>}

      {d && (
        <div className="grid gap-8 md:grid-cols-[1fr_22rem]">
          <div className="space-y-8">
            {/* ────────── metrics */}
            <section>
              <h2 className="text-sm font-medium text-ink-900 mb-3">Metrics</h2>
              <dl className="grid gap-3 grid-cols-2 md:grid-cols-4">
                <Stat k="predictions" v={d.inference_count.toString()} />
                <Stat
                  k="errors"
                  v={d.error_count.toString()}
                  tone={d.error_count > 0 ? 'danger' : undefined}
                />
                <Stat
                  k="p50 latency"
                  v={d.p50_latency_ms != null ? `${d.p50_latency_ms.toFixed(1)}ms` : '—'}
                />
                <Stat
                  k="p95 latency"
                  v={d.p95_latency_ms != null ? `${d.p95_latency_ms.toFixed(1)}ms` : '—'}
                />
              </dl>
              <p className="hint mt-3">
                Metrics are rolling over the last 100 predictions.{' '}
                {d.last_inference_at
                  ? `Last hit ${new Date(d.last_inference_at).toLocaleString()}.`
                  : 'No predictions yet.'}
              </p>
            </section>

            <Tabs
              aria-label="Deployment sections"
              value={depTab}
              onChange={setDepTab}
              tabs={[
                { value: 'test', label: 'Test' },
                { value: 'versions', label: 'Versions' },
                { value: 'predictions', label: 'Predictions' },
                { value: 'drift', label: 'Drift' },
                { value: 'retraining', label: 'Retraining' },
              ]}
            >
              {/* Kept mounted (hidden) so the form state survives tab switches. */}
              <div hidden={depTab !== 'test'}>
                <PredictTester endpointSlug={d.endpoint_slug} pipelineId={d.pipeline_id} />
              </div>
              {depTab === 'versions' && (
                <DeploymentVersionsCard deploymentId={d.id} currentPipelineId={d.pipeline_id} />
              )}
              {depTab === 'predictions' && <PredictionLogsCard deploymentId={d.id} />}
              {depTab === 'drift' && (
                <div className="space-y-6">
                  <DriftAlertsPanel deploymentId={d.id} />
                  <DriftReportsCard deploymentId={d.id} />
                </div>
              )}
              {depTab === 'retraining' && <RetrainingPanel deploymentId={d.id} />}
            </Tabs>
          </div>

          {/* ────────── right column — metadata */}
          <aside className="space-y-4">
            <div className="card space-y-2 text-sm">
              <h3 className="text-sm font-medium text-ink-900">Metadata</h3>
              <MetaRow k="deployment_id" v={d.id} />
              <MetaRow k="workspace_id" v={d.workspace_id} />
              <MetaRow k="pipeline_id" v={d.pipeline_id ?? '—'} />
              <MetaRow k="created" v={new Date(d.created_at).toLocaleString()} />
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}

function Stat({
  k,
  v,
  tone,
}: {
  k: string;
  v: string;
  tone?: 'danger';
}) {
  return (
    <div className="card">
      <p className="text-xs uppercase tracking-wider text-ink-500">{k}</p>
      <p
        className={`mt-1 font-mono text-2xl tabular-nums ${
          tone === 'danger' ? 'text-danger-500' : 'text-ink-900'
        }`}
      >
        {v}
      </p>
    </div>
  );
}

function MetaRow({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-xs text-ink-500 font-mono shrink-0">{k}</span>
      <span className="text-xs text-ink-900 font-mono text-right break-all" title={v}>
        {v}
      </span>
    </div>
  );
}
