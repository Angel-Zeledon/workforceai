/**
 * Deploy step of a pipeline: its endpoints (URL, status, a box to try them)
 * and the form to put any of its models to work, all in place.
 */
import { ArrowUpRight, FlaskConical, Rocket } from 'lucide-react';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { deploymentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { Deployment, Run } from '@/api/types';
import { DeployExportPanel } from '@/components/deploy/DeployExportPanel';
import { authLabel, statusLabel, statusTone } from '@/components/deploy/deploymentStatus';
import { StatusChip } from '@/components/deploy/StatusChip';
import { UseEndpointCard } from '@/components/deploy/UseEndpointCard';
import { PipelineRunPicker } from '@/components/PipelineRunPicker';
import { PredictTester } from '@/components/PredictTester';
import { StageBlocked } from '@/components/StageBlocked';
import { StageHeading } from '@/components/StageHeading';
import type { StageKey } from '@/components/stageBar.helpers';
import { Button } from '@/components/ui/Button';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { useRunResults } from '@/pages/useRunResults';

export interface PipelineDeployStageProps {
  wsId: string;
  runs: readonly Run[];
  runId: string | null;
  onRun: (runId: string) => void;
  onGo: (stage: StageKey) => void;
  /** Model chosen in Results. */
  trialId: string | null;
  /** Deployment to open first (the one just made, the last one looked at). */
  deploymentId: string | null;
  onDeployment: (id: string | null) => void;
}

/** Live deployments of models trained by this pipeline, newest first. */
export function usePipelineDeployments(wsId: string, runs: readonly Run[]) {
  const query = useQuery({
    queryKey: ['deployments', 'by-workspace', wsId],
    queryFn: () => deploymentsApi.list(wsId),
    enabled: !!wsId && runs.length > 0,
    staleTime: 30_000,
  });
  const ids = new Set(runs.map((r) => r.id));
  const items = (query.data ?? [])
    .filter((d) => d.run_id !== null && ids.has(d.run_id) && d.status !== 'archived')
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  return { items, isLoading: query.isLoading, error: query.error };
}

export function PipelineDeployStage({
  wsId,
  runs,
  runId,
  onRun,
  onGo,
  trialId,
  deploymentId,
  onDeployment,
}: PipelineDeployStageProps) {
  const { t } = useTranslation('studio');
  const deployments = usePipelineDeployments(wsId, runs);
  const trained = runs.filter((r) => r.status === 'succeeded');
  const heading = (
    <StageHeading id="deploy-stage-title" title={t('deployStage.title')} lead={t('deployStage.lead')} />
  );
  if (!runId || trained.length === 0) {
    const pending = runs.some((r) => r.status === 'queued' || r.status === 'running');
    return (
      <section aria-labelledby="deploy-stage-title">
        {heading}
        <StageBlocked
          icon={Rocket}
          title={pending ? t('deployStage.trainingTitle') : t('deployStage.noneTitle')}
          body={pending ? t('deployStage.trainingBody') : t('deployStage.noneBody')}
          action={t('resultsStage.goTrain')}
          onAction={() => onGo('train')}
        />
      </section>
    );
  }
  return (
    <section aria-labelledby="deploy-stage-title" className="space-y-6">
      {heading}
      <div>
        <h3 className="mb-2 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
          {t('deployStage.existing', { count: deployments.items.length })}
        </h3>
        {deployments.error ? (
          <p className="error">{errorMessage(deployments.error)}</p>
        ) : deployments.items.length === 0 ? (
          <p className="text-[13px] text-ink-600 dark:text-ink-300">
            {deployments.isLoading ? t('states.loading', { ns: 'common' }) : t('deployStage.noDeployments')}
          </p>
        ) : (
          <ul className="space-y-2">
            {deployments.items.map((d) => (
              <DeploymentRow
                key={d.id}
                deployment={d}
                open={deploymentId === d.id}
                onToggle={() => onDeployment(deploymentId === d.id ? null : d.id)}
              />
            ))}
          </ul>
        )}
      </div>
      <DeployForm key={runId} runs={runs} runId={runId} onRun={onRun} onGo={onGo} trialId={trialId} />
    </section>
  );
}

function DeploymentRow({
  deployment: d,
  open,
  onToggle,
}: {
  deployment: Deployment;
  open: boolean;
  onToggle: () => void;
}) {
  const { t } = useTranslation('studio');
  const { t: td } = useTranslation('deploy');
  const panelId = `deployment-${d.id}`;
  return (
    <li className="rounded-[12px] border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2">
            <span className="truncate font-mono text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">
              {d.endpoint_slug}
            </span>
            <StatusChip tone={statusTone(d.status)}>{statusLabel(td, d.status)}</StatusChip>
          </p>
          <p className="mt-0.5 text-[12.5px] text-ink-500 dark:text-ink-400">
            {authLabel(td, d.auth_mode)}
            {' · '}
            {td('deployments.rowPredictions', {
              count: d.inference_count,
              formatted: formatInteger(d.inference_count),
            })}
            {' · '}
            {formatDateTime(d.created_at)}
          </p>
        </div>
        <Button icon={FlaskConical} aria-expanded={open} aria-controls={panelId} onClick={onToggle}>
          {open ? t('deployStage.hide') : t('deployStage.tryIt')}
        </Button>
        <Link
          to={`/deployments/${d.id}`}
          className="inline-flex items-center gap-1 text-[13px] font-medium text-accent-700 underline-offset-2 hover:underline dark:text-accent-300"
        >
          {t('deployStage.openDeployment')}
          <ArrowUpRight size={14} aria-hidden />
        </Link>
      </div>
      {open && (
        <div id={panelId} className="space-y-4 border-t border-[#f1f1f3] px-4 py-4 dark:border-ink-800">
          <UseEndpointCard deploymentId={d.id} slug={d.endpoint_slug} urlOnly />
          <PredictTester endpointSlug={d.endpoint_slug} pipelineId={d.pipeline_id} active={d.status === 'active'} />
        </div>
      )}
    </li>
  );
}

function DeployForm({
  runs,
  runId,
  onRun,
  onGo,
  trialId,
}: Pick<PipelineDeployStageProps, 'runs' | 'onRun' | 'onGo' | 'trialId'> & { runId: string }) {
  const { t } = useTranslation('studio');
  const data = useRunResults(runId);
  const [initial] = useState(trialId);
  const { items, best, run, trials } = data;
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('deployStage.newTitle')}</h3>
        <PipelineRunPicker runs={runs} runId={runId} onRun={onRun} />
      </div>
      {trials.isLoading || run.isLoading ? (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('states.loading', { ns: 'common' })}
        </p>
      ) : items.some((x) => x.has_artifact && !x.is_baseline) ? (
        <DeployExportPanel
          runId={runId}
          workspaceId={run.data?.workspace_id}
          trials={items.map((x) => ({ ...x, name: data.nameOf(x) }))}
          defaultTrialId={initial ?? best?.id}
          initialTab="deploy"
        />
      ) : (
        <StageBlocked
          icon={Rocket}
          title={t('deployStage.noModelsTitle')}
          body={t('deployStage.noModelsBody')}
          action={t('deployStage.goResults')}
          onAction={() => onGo('results')}
        />
      )}
    </div>
  );
}
