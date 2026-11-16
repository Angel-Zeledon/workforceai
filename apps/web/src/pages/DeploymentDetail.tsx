/**
 * /deployments/:deploymentId — single deployment view.
 *
 * Layout:
 *  - Header: slug, status pill, who can call it, the model behind it.
 *  - A compact strip of live counters (all straight from the API).
 *  - Tabs: Test (single prediction), Batch predict (file in, file out),
 *    Versions, Predictions, Drift, Retraining.
 *  - Right column: identifiers for support / API use.
 */

import { useState } from 'react';
import type { ComponentType } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Activity, CircleAlert, Clock, Gauge, Info, Timer, Trash2 } from 'lucide-react';
import { deploymentsApi, pipelinesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { BackButton } from '@/components/BackButton';
import { DeploymentVersionsCard } from '@/components/DeploymentVersionsCard';
import { DriftReportsCard } from '@/components/DriftReportsCard';
import { BatchPredictPanel } from '@/components/deploy/BatchPredictPanel';
import {
  authLabel,
  formatLatency,
  statusLabel,
  statusTone,
} from '@/components/deploy/deploymentStatus';
import { StatusChip } from '@/components/deploy/StatusChip';
import { DriftAlertsPanel } from '@/components/monitoring/DriftAlertsPanel';
import { RetrainingPanel } from '@/components/monitoring/RetrainingPanel';
import { PredictionLogsCard } from '@/components/PredictionLogsCard';
import { PredictTester } from '@/components/PredictTester';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

type DepTab = 'test' | 'batch' | 'versions' | 'predictions' | 'drift' | 'retraining';

export function DeploymentDetail() {
  const { t } = useTranslation('deploy');
  const { deploymentId = '' } = useParams<{ deploymentId: string }>();
  const nav = useNavigate();
  const [depTab, setDepTabState] = useState<DepTab>('test');
  // The batch panel mounts on first visit, then stays mounted so a running job keeps being followed.
  const [batchSeen, setBatchSeen] = useState(false);
  const setDepTab = (next: DepTab) => {
    if (next === 'batch') setBatchSeen(true);
    setDepTabState(next);
  };
  const qc = useQueryClient();

  const deployment = useQuery({
    queryKey: ['deployments', deploymentId],
    queryFn: () => deploymentsApi.get(deploymentId),
    enabled: !!deploymentId,
    refetchInterval: 3000, // keep metrics counters live
  });
  // Read-only workspace roles cannot delete, roll back or batch-predict.
  const { canWrite } = useWorkspaceAccess(deployment.data?.workspace_id);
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
    <div className="space-y-5">
      <PageHeader
        title={<span className="font-mono">{d?.endpoint_slug ?? t('states.loading', { ns: 'common' })}</span>}
        subtitle={
          d ? (
            <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
              <StatusChip tone={statusTone(d.status)}>{statusLabel(t, d.status)}</StatusChip>
              <span>{t('detail.access', { mode: authLabel(t, d.auth_mode) })}</span>
              {pipeline.data && (
                <span>
                  <Trans
                    t={t}
                    i18nKey="detail.model"
                    components={{
                      link: (
                        <Link
                          to={
                            pipeline.data.registered_model_id
                              ? `/workspaces/${d.workspace_id}/models/${pipeline.data.registered_model_id}`
                              : `/workspaces/${d.workspace_id}/models`
                          }
                          className="text-accent-600 hover:underline dark:text-accent-400"
                        >
                          {pipeline.data.name}
                        </Link>
                      ),
                    }}
                  />
                </span>
              )}
            </span>
          ) : undefined
        }
        breadcrumb={
          <>
            <BackButton />
            <nav aria-label={t('detail.breadcrumbAria')} className="flex flex-wrap items-center gap-1 text-xs text-ink-500">
              <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
                {t('detail.breadcrumbWorkspaces')}
              </Link>
              <span aria-hidden>/</span>
              {d ? (
                <>
                  <Link
                    to={`/workspaces/${d.workspace_id}/deployments`}
                    className="hover:text-ink-900 dark:hover:text-ink-50"
                  >
                    {t('detail.breadcrumbDeployments')}
                  </Link>
                  <span aria-hidden>/</span>
                </>
              ) : null}
              <span className="font-mono">{d?.endpoint_slug ?? '...'}</span>
            </nav>
          </>
        }
        actions={
          canWrite && (
          <Button
            icon={Trash2}
            className="text-danger-700 hover:!bg-danger-50 dark:text-danger-500 dark:hover:!bg-danger-500/10"
            onClick={() => {
              if (
                window.confirm(t('detail.deleteConfirm', { slug: d?.endpoint_slug }))
              ) {
                remove.mutate();
              }
            }}
            disabled={!d || remove.isPending}
          >
            {remove.isPending ? t('detail.deleting') : t('actions.delete', { ns: 'common' })}
          </Button>
          )
        }
      />
      {deployment.error && <p className="error">{errorMessage(deployment.error)}</p>}
      {remove.error && <p className="error">{errorMessage(remove.error)}</p>}

      {d && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_18rem]">
          <div className="min-w-0 space-y-5">
            <section aria-label={t('detail.metricsAria')} className="space-y-2">
              <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <Stat icon={Activity} k={t('detail.predictions')} v={formatInteger(d.inference_count)} />
                <Stat
                  icon={CircleAlert}
                  k={t('detail.errors')}
                  v={formatInteger(d.error_count)}
                  tone={d.error_count > 0 ? 'danger' : undefined}
                />
                <Stat icon={Timer} k={t('detail.p50')} v={formatLatency(t, d.p50_latency_ms)} />
                <Stat icon={Gauge} k={t('detail.p95')} v={formatLatency(t, d.p95_latency_ms)} />
              </dl>
              <p className="flex items-center gap-1.5 text-[12px] text-ink-500">
                <Clock className="h-3.5 w-3.5 shrink-0" aria-hidden />
                <span>
                  {t('detail.latencyNote')}{' '}
                  {d.last_inference_at
                    ? t('detail.lastPrediction', { date: formatDateTime(d.last_inference_at) })
                    : t('detail.noPredictions')}
                </span>
              </p>
            </section>

            <Tabs
              aria-label={t('detail.tabsAria')}
              value={depTab}
              onChange={setDepTab}
              tabs={[
                { value: 'test', label: t('detail.tabs.test') },
                { value: 'batch', label: t('detail.tabs.batch') },
                { value: 'versions', label: t('detail.tabs.versions') },
                { value: 'predictions', label: t('detail.tabs.predictions') },
                { value: 'drift', label: t('detail.tabs.drift') },
                { value: 'retraining', label: t('detail.tabs.retraining') },
              ]}
            >
              {/* Kept mounted (hidden) so the form state survives tab switches. */}
              <div hidden={depTab !== 'test'}>
                <PredictTester endpointSlug={d.endpoint_slug} pipelineId={d.pipeline_id} />
              </div>
              {batchSeen && (
                <div hidden={depTab !== 'batch'}>
                  <BatchPredictPanel
                    deploymentId={d.id}
                    active={d.status === 'active'}
                    pipelineId={d.pipeline_id}
                    canWrite={canWrite}
                  />
                </div>
              )}
              {depTab === 'versions' && (
                <DeploymentVersionsCard
                  deploymentId={d.id}
                  currentPipelineId={d.pipeline_id}
                  canWrite={canWrite}
                />
              )}
              {depTab === 'predictions' && <PredictionLogsCard deploymentId={d.id} />}
              {depTab === 'drift' && (
                <div className="space-y-5">
                  <DriftAlertsPanel deploymentId={d.id} />
                  <DriftReportsCard deploymentId={d.id} />
                </div>
              )}
              {depTab === 'retraining' && <RetrainingPanel deploymentId={d.id} />}
            </Tabs>
          </div>

          <aside className="min-w-0">
            <Card
              header={
                <>
                  <Info className="h-4 w-4 text-ink-500" aria-hidden />
                  <span>{t('detail.details')}</span>
                </>
              }
            >
              <dl className="space-y-2">
                <MetaRow k={t('detail.deploymentId')} v={d.id} mono />
                <MetaRow k={t('detail.workspaceId')} v={d.workspace_id} mono />
                <MetaRow k={t('detail.pipelineId')} v={d.pipeline_id ?? '-'} mono />
                <MetaRow k={t('fields.created', { ns: 'common' })} v={formatDateTime(d.created_at)} />
              </dl>
            </Card>
          </aside>
        </div>
      )}
    </div>
  );
}

function Stat({
  icon: Icon,
  k,
  v,
  tone,
}: {
  icon: ComponentType<{ className?: string }>;
  k: string;
  v: string;
  tone?: 'danger';
}) {
  return (
    <div className="rounded-xl border border-[#ececef] bg-white px-3 py-2.5 dark:border-ink-800 dark:bg-ink-900">
      <dt className="flex items-center gap-1.5 text-[11.5px] font-medium text-ink-500">
        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
        {k}
      </dt>
      <dd
        className={`mt-0.5 font-mono text-lg tabular-nums ${
          tone === 'danger'
            ? 'text-danger-700 dark:text-danger-500'
            : 'text-ink-900 dark:text-ink-50'
        }`}
      >
        {v}
      </dd>
    </div>
  );
}

function MetaRow({ k, v, mono }: { k: string; v: string; mono?: boolean }) {
  return (
    <div className="space-y-0.5">
      <dt className="text-[11.5px] text-ink-500">{k}</dt>
      <dd
        className={`break-all text-[12.5px] text-ink-900 dark:text-ink-100 ${mono ? 'font-mono' : ''}`}
        title={v}
      >
        {v}
      </dd>
    </div>
  );
}
