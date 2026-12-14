/**
 * /deployments/:deploymentId — single deployment view.
 *
 * Layout:
 *  - Header: slug, status pill, who can call it, the model behind it.
 *  - URL tabs (?tab=): Overview (counters, recent predictions, identifiers),
 *    Test (single + batch prediction), Schedule (scheduled predictions), Monitor (drift, alerts, retraining),
 *    Versions.
 */

import { DeploymentDecisionCard } from '@/components/impact/DeploymentDecisionCard';
import { RuleReviewBanner } from '@/components/impact/RuleReviewBanner';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';
import { useState } from 'react';
import type { ComponentType } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Trans, useTranslation } from 'react-i18next';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Activity, ArrowLeft, CircleAlert, Clock, Gauge, Info, Timer, Trash2 } from 'lucide-react';
import { deploymentsApi, pipelinesApi, runsApi, schedulesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { DeploymentCostCard } from '@/components/DeploymentCostCard';
import { DeploymentVersionsCard } from '@/components/DeploymentVersionsCard';
import { BacktestPanel } from '@/components/backtest/BacktestPanel';
import { HoldoutPanel } from '@/components/deploy/HoldoutPanel';
import { SavedBatchCard } from '@/components/deploy/SavedBatchCard';
import { ApprovalsPanel } from '@/components/deploy/ApprovalsPanel';
import { ValidationOverrideBanner, ValidationPanel } from '@/components/deploy/ValidationPanel';
import { ChallengersPanel } from '@/components/deploy/ChallengersPanel';
import { ServingTab } from '@/components/serving/ServingTab';
import { CompliancePanel } from '@/components/compliance/CompliancePanel';
import { ValidationReportPanel } from '@/components/valreport/ValidationReportPanel';
import { EvidencePanel } from '@/components/evidence/EvidencePanel';
import { DriftReportsCard } from '@/components/DriftReportsCard';
import { SheetsTab } from '@/components/deploy/SheetsTab';
import { CrmPushTab } from '@/components/deploy/CrmPushTab';
import { UseEndpointCard } from '@/components/deploy/UseEndpointCard';
import { AgentToolCard } from '@/components/restgaps/AgentToolCard';
import { BatchPredictPanel } from '@/components/deploy/BatchPredictPanel';
import { PredictionSinkPanel } from '@/components/deploy/PredictionSinkCard';
import { PartitionedBatchCard } from '@/components/scale/PartitionedBatchCard';
import {
  authLabel,
  formatLatency,
  statusLabel,
  statusTone,
} from '@/components/deploy/deploymentStatus';
import { StatusChip } from '@/components/deploy/StatusChip';
import { ModelMonitorPanel } from '@/components/modelmonitor/ModelMonitorPanel';
import { DriftAlertsPanel } from '@/components/monitoring/DriftAlertsPanel';
import { OutcomesPanel } from '@/components/monitoring/OutcomesPanel';
import { RetrainingPanel } from '@/components/monitoring/RetrainingPanel';
import { PredScheduleTab } from '@/components/predsched/PredScheduleTab';
import { ActionsTab } from '@/components/actions/ActionsTab';
import { PredictionLogsCard } from '@/components/PredictionLogsCard';
import { LineageToggle } from '@/components/lineage/LineageToggle';
import { WhatIfPanel } from '@/components/whatif/WhatIfPanel';
import { PredictTester } from '@/components/PredictTester';
import { DryRunPanel } from '@/components/deploy/DryRunPanel';
import { PublicFormCard } from '@/components/deploy/PublicFormCard';
import { ReasonCodesCard } from '@/components/deploy/ReasonCodesCard';
import { FeatureLookupsCard } from '@/components/featstore/FeatureLookupsCard';
import { DeploymentTransformsCard } from '@/components/featstore/FeaturePlatformPanels';
import { Card } from '@/components/ui/Card';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { openInPipelineHref } from '@/nav/runLinks';
import { useUrlTab } from '@/nav/useUrlTab';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { CommentsPanel } from '@/components/CommentsPanel';

type DepTab =
  | 'overview'
  | 'test'
  | 'sheets'
  | 'whatif'
  | 'schedule'
  | 'crm'
  | 'actions'
  | 'monitor'
  | 'challengers'
  | 'serving'
  | 'compliance'
  | 'validation'
  | 'evidence'
  | 'approvals'
  | 'versions';

export function DeploymentDetail() {
  const { t } = useTranslation('deploy');
  const { t: tv } = useTranslation('valreport');
  const { deploymentId = '' } = useParams<{ deploymentId: string }>();
  const nav = useNavigate();
  const tab = useUrlTab<DepTab>({
    tabs: [
      { value: 'overview', label: t('detail.tabs.overview') },
      { value: 'test', label: t('detail.tabs.test') },
      { value: 'sheets', label: t('detail.tabs.sheets') },
      { value: 'whatif', label: t('detail.tabs.whatif') },
      { value: 'schedule', label: t('detail.tabs.schedule') },
      { value: 'crm', label: t('detail.tabs.crm') },
      { value: 'actions', label: t('detail.tabs.actions') },
      { value: 'monitor', label: t('detail.tabs.monitor') },
      { value: 'challengers', label: t('detail.tabs.challengers') },
      { value: 'serving', label: t('detail.tabs.serving') },
      { value: 'compliance', label: t('detail.tabs.compliance') },
      { value: 'validation', label: tv('tab') },
      { value: 'evidence', label: t('detail.tabs.evidence') },
      { value: 'approvals', label: t('detail.tabs.approvals') },
      { value: 'versions', label: t('detail.tabs.versions') },
    ],
    'aria-label': t('detail.tabsAria'),
  });
  const depTab = tab.value;
  // The test panel (single + batch) mounts on first visit, then stays mounted
  // so form state and a running batch job survive tab switches.
  const [testSeen, setTestSeen] = useState(depTab === 'test');
  if (depTab === 'test' && !testSeen) setTestSeen(true);
  const qc = useQueryClient();

  const deployment = useQuery({
    queryKey: ['deployments', deploymentId],
    queryFn: () => deploymentsApi.get(deploymentId),
    enabled: !!deploymentId,
    // Keep metrics counters live, but stop once the request fails (404, 403, offline).
    refetchInterval: (q) => (q.state.status === 'error' ? false : 3000),
    retry: (count, err) => count < 2 && !isClientError(err),
  });
  // Read-only workspace roles cannot delete, roll back or batch-predict.
  const { canWrite, isAdmin } = useWorkspaceAccess(deployment.data?.workspace_id);
  const pipeline = useQuery({
    queryKey: ['pipelines', deployment.data?.pipeline_id],
    queryFn: () => pipelinesApi.get(deployment.data!.pipeline_id!),
    enabled: !!deployment.data?.pipeline_id,
  });

  // Schedules aimed at this deployment would start failing once it is gone.
  const schedules = useQuery({
    queryKey: ['workspaces', deployment.data?.workspace_id, 'schedules'],
    queryFn: () => schedulesApi.list(deployment.data!.workspace_id),
    enabled: !!deployment.data?.workspace_id && canWrite,
  });
  const scheduleCount = (schedules.data?.items ?? []).filter((s) => s.target_id === deploymentId).length;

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
  // The pipeline whose run trained this model (same cache as the breadcrumb).
  const run = useQuery({
    queryKey: ['runs', d?.run_id],
    queryFn: () => runsApi.get(d!.run_id!),
    enabled: !!d?.run_id,
    retry: false,
  });
  const inPipeline = run.data ? openInPipelineHref(run.data, 'deploy') : null;

  return (
    <div className="space-y-5">
      <PageHeader
        title={
          d ? (
            <span className="font-mono">{d.endpoint_slug}</span>
          ) : deployment.isError ? (
            t('detail.unavailableTitle')
          ) : (
            <span className="font-mono">{t('states.loading', { ns: 'common' })}</span>
          )
        }
        status={d ? <StatusChip tone={statusTone(d.status)}>{statusLabel(t, d.status)}</StatusChip> : undefined}
        meta={
          d ? (
            <>
              <span className="inline-flex items-center gap-1">
                {t('detail.access', { mode: authLabel(t, d.auth_mode) })}
                <HelpTip id="deploy.accessMode" />
              </span>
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
              {d.model && (
                <span data-testid="deployment-model">
                  {modelSummary(t, d.model)}
                  {d.model.run_id && d.model.trial_id && (
                    <>
                      {' · '}
                      <Link
                        to={`/runs/${d.model.run_id}/trials/${d.model.trial_id}`}
                        className="text-accent-600 hover:underline dark:text-accent-400"
                      >
                        {t('model.trialLink')}
                      </Link>
                    </>
                  )}
                </span>
              )}
              {inPipeline && (
                <Link to={inPipeline} className="text-accent-600 hover:underline dark:text-accent-400">
                  {t('detail.openInPipeline')}
                </Link>
              )}
            </>
          ) : undefined
        }
        overflow={
          canWrite
            ? [
                {
                  label: remove.isPending ? t('detail.deleting') : t('actions.delete', { ns: 'common' }),
                  icon: Trash2,
                  destructive: true,
                  disabled: !d || remove.isPending,
                  onSelect: () => remove.mutate(),
                  confirm: {
                    title: t('detail.deleteTitle'),
                    body: `${t('detail.deleteConfirm', { slug: d?.endpoint_slug })}${
                      scheduleCount > 0 ? ` ${t('detail.deleteSchedules', { count: scheduleCount })}` : ''
                    }`,
                    confirmLabel: t('actions.delete', { ns: 'common' }),
                  },
                },
              ]
            : undefined
        }
        tabs={<Tabs {...tab.tabsProps} />}
      />
      {deployment.isError && !d && (
        <div className="space-y-3">
          <RetryErrorCard
            title={t('detail.unavailableTitle')}
            error={deployment.error}
            onRetry={() => void deployment.refetch()}
          />
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-sm text-accent-600 hover:underline dark:text-accent-400"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden />
            {t('detail.backToWorkspaces')}
          </Link>
        </div>
      )}
      {remove.error && <p className="error">{errorMessage(remove.error)}</p>}

      {d && (
        <div {...tab.panelProps} className="min-w-0 space-y-5">
          <ValidationOverrideBanner override={d.validation_override} />
          <RuleReviewBanner deployment={d} canWrite={canWrite} />
          {depTab === 'overview' && <UseEndpointCard deploymentId={d.id} slug={d.endpoint_slug} />}
          {depTab === 'overview' && <AgentToolCard slug={d.endpoint_slug} active={d.status === 'active'} />}
          {depTab === 'overview' && (
            <PublicFormCard deploymentId={d.id} active={d.status === 'active'} canWrite={canWrite} />
          )}
          {depTab === 'overview' && d.decision_rule && !d.decision_rule.needs_review && (
            <ReasonCodesCard deploymentId={d.id} canWrite={canWrite} />
          )}
          {depTab === 'overview' && (
            <FeatureLookupsCard deploymentId={d.id} workspaceId={d.workspace_id} canWrite={canWrite} />
          )}
          {depTab === 'overview' && (
            <DeploymentTransformsCard deploymentId={d.id} workspaceId={d.workspace_id} canWrite={canWrite} />
          )}
          {depTab === 'overview' && (
            <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_18rem]">
              <div className="min-w-0 space-y-5">
                <section aria-label={t('detail.metricsAria')} className="space-y-2">
                  <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    <Stat icon={Activity} k={t('detail.predictions')} v={formatInteger(d.inference_count)} />
                    <Stat
                      icon={CircleAlert}
                      k={t('detail.errors')}
                      help="deploy.errorsCount"
                      v={formatInteger(d.error_count)}
                      tone={d.error_count > 0 ? 'danger' : undefined}
                    />
                    <Stat icon={Timer} help="deploy.latencyP50" k={t('detail.p50')} v={formatLatency(t, d.p50_latency_ms)} />
                    <Stat icon={Gauge} help="deploy.latencyP95" k={t('detail.p95')} v={formatLatency(t, d.p95_latency_ms)} />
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
                <PredictionLogsCard deploymentId={d.id} />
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
                <div className="mt-5">
                  <DeploymentDecisionCard deployment={d} canWrite={canWrite} />
                </div>
              </aside>
            </div>
          )}
          {/* Kept mounted (hidden) so the form state survives tab switches. */}
          {testSeen && (
            <div hidden={depTab !== 'test'} className="space-y-5">
              <UseEndpointCard deploymentId={d.id} slug={d.endpoint_slug} urlOnly />
              <PredictTester
                deploymentId={d.id}
                endpointSlug={d.endpoint_slug}
                pipelineId={d.pipeline_id}
                active={d.status === 'active'}
              />
              <DryRunPanel deploymentId={d.id} endpointSlug={d.endpoint_slug} active={d.status === 'active'} />
              <BatchPredictPanel
                deploymentId={d.id}
                active={d.status === 'active'}
                pipelineId={d.pipeline_id}
                canWrite={canWrite}
                defaultControlPct={d.default_control_pct ?? 0}
              />
              <SavedBatchCard deploymentId={d.id} active={d.status === 'active'} canWrite={canWrite} />
              <PartitionedBatchCard deploymentId={d.id} workspaceId={d.workspace_id} active={d.status === 'active'} canWrite={canWrite} />
              <PredictionSinkPanel deploymentId={d.id} workspaceId={d.workspace_id} canWrite={canWrite} isAdmin={isAdmin} />
              <HoldoutPanel deploymentId={d.id} active={d.status === 'active'} canWrite={canWrite} />
              <BacktestPanel
                target={{ kind: 'deployment', deploymentId: d.id }}
                workspaceId={d.workspace_id}
                canWrite={canWrite}
                disabled={d.status !== 'active'}
              />
            </div>
          )}
          {depTab === 'whatif' && d.status === 'active' && <WhatIfPanel target={{ kind: 'deployment', deploymentId: d.id }} />}
          {depTab === 'schedule' && (
            <PredScheduleTab
              deploymentId={d.id}
              workspaceId={d.workspace_id}
              active={d.status === 'active'}
              canWrite={canWrite}
              defaultControlPct={d.default_control_pct ?? 0}
            />
          )}
          {depTab === 'crm' && (
            <CrmPushTab
              deploymentId={d.id}
              workspaceId={d.workspace_id}
              active={d.status === 'active'}
              canWrite={canWrite}
              defaultControlPct={d.default_control_pct ?? 0}
            />
          )}
          {depTab === 'actions' && (
            <ActionsTab
              deploymentId={d.id}
              workspaceId={d.workspace_id}
              canWrite={canWrite}
              isAdmin={isAdmin}
            />
          )}
          {depTab === 'sheets' && <SheetsTab deploymentId={d.id} slug={d.endpoint_slug} />}
          {depTab === 'monitor' && (
            <div className="space-y-5">
              <ModelMonitorPanel deploymentId={d.id} canWrite={canWrite} canAdmin={isAdmin} />
              <DriftAlertsPanel deploymentId={d.id} canWrite={canWrite} canAdmin={isAdmin} />
              <DriftReportsCard deploymentId={d.id} canWrite={canWrite} />
              <OutcomesPanel deploymentId={d.id} canWrite={canWrite} />
              <RetrainingPanel deploymentId={d.id} canAdmin={isAdmin} />
            </div>
          )}
          {depTab === 'compliance' && <CompliancePanel deploymentId={d.id} />}
          {depTab === 'validation' && <ValidationReportPanel scope={{ kind: 'deployment', deploymentId: d.id }} />}
          {depTab === 'evidence' && <EvidencePanel deploymentId={d.id} />}
          {depTab === 'challengers' && (
            <ChallengersPanel
              deploymentId={d.id}
              workspaceId={d.workspace_id}
              championPipelineId={d.pipeline_id}
              canWrite={canWrite}
              isAdmin={isAdmin}
            />
          )}
          {depTab === 'serving' && (
            <ServingTab
              deploymentId={d.id}
              workspaceId={d.workspace_id}
              slug={d.endpoint_slug}
              canWrite={canWrite}
              isAdmin={isAdmin}
            />
          )}
          {depTab === 'approvals' && (
            <ApprovalsPanel deploymentId={d.id} status={d.status} canWrite={canWrite} />
          )}
          {depTab === 'approvals' && (
            <ValidationPanel deploymentId={d.id} workspaceId={d.workspace_id} canWrite={canWrite} />
          )}
          {depTab === 'versions' && <DeploymentCostCard deploymentId={d.id} />}
          {depTab === 'overview' && (
            <section aria-label={t('detail.discussion')} className="space-y-3">
              <CommentsPanel target="deployment" targetId={d.id} projectId={null} workspaceId={d.workspace_id} />
            </section>
          )}
          {depTab === 'overview' && <LineageToggle wsId={d.workspace_id} kind="deployment" id={d.id} />}
          {depTab === 'versions' && (
            <DeploymentVersionsCard
              deploymentId={d.id}
              currentPipelineId={d.pipeline_id}
              canWrite={canWrite}
            />
          )}
        </div>
      )}
    </div>
  );
}

function isClientError(err: unknown): boolean {
  const status = (err as { response?: { status?: number } } | null)?.response?.status;
  return status != null && status >= 400 && status < 500;
}

function Stat({
  icon: Icon,
  k,
  v,
  tone,
  help,
}: {
  icon: ComponentType<{ className?: string }>;
  k: string;
  v: string;
  tone?: 'danger';
  help?: HelpId;
}) {
  return (
    <div className="rounded-xl border border-[#ececef] bg-white px-3 py-2.5 dark:border-ink-800 dark:bg-ink-900">
      <dt className="flex items-center gap-1.5 text-[11.5px] font-medium text-ink-500">
        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
        {help ? <WithHelp id={help}>{k}</WithHelp> : k}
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
