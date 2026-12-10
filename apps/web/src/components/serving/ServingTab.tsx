/**
 * "Serving" tab of a deployment: where it runs (inside the app or on a
 * dedicated runtime), request batching, the latency / error target (SLO),
 * gradual rollouts of a challenger, answers delivered later (async), stream
 * consumers and a load test. Every figure comes from the API.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { servingApi, servingRuntimesApi } from '@/api/endpoints';
import type { DeploymentServing, DeploymentServingConfigUpdate } from '@/api/types';
import { WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { AsyncCard } from './AsyncCard';
import { BatchingCard } from './BatchingCard';
import { LoadTestCard } from './LoadTestCard';
import { RolloutCard } from './RolloutCard';
import { RuntimeCard } from './RuntimeCard';
import { SloCard } from './SloCard';
import { StreamsCard } from './StreamsCard';

export interface ServingTabProps {
  deploymentId: string;
  workspaceId: string;
  slug: string;
  canWrite: boolean;
  isAdmin: boolean;
}

export function ServingTab({ deploymentId, workspaceId, slug, canWrite, isAdmin }: ServingTabProps) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const key = ['serving', deploymentId] as const;
  const serving = useQuery({
    queryKey: key,
    queryFn: () => servingApi.get(deploymentId),
    // SLO figures and rollout progress move on their own.
    refetchInterval: (q) => (q.state.status === 'error' ? false : 15_000),
  });
  const runtimes = useQuery({
    queryKey: ['serving-runtimes', workspaceId],
    queryFn: () => servingRuntimesApi.list(workspaceId),
    enabled: !!workspaceId,
  });
  const save = useMutation({
    mutationFn: (body: DeploymentServingConfigUpdate) => servingApi.update(deploymentId, body),
    onSuccess: (data: DeploymentServing) => {
      qc.setQueryData(key, data);
      void qc.invalidateQueries({ queryKey: ['serving-runtimes', workspaceId] });
    },
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: key });

  if (serving.isError) {
    return (
      <RetryErrorCard
        title={t('serving.loadError')}
        error={serving.error}
        onRetry={() => void serving.refetch()}
      />
    );
  }
  if (!serving.data) return <p className="hint">{t('states.loading', { ns: 'common' })}</p>;
  const data = serving.data;

  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
        <WithHelp id="deploy.servingRuntime">{t('serving.intro')}</WithHelp>
      </p>
      {!canWrite && <p className="text-[12px] text-ink-500">{t('serving.viewOnly')}</p>}
      {save.error && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(save.error)}
        </p>
      )}
      <RuntimeCard
        data={data}
        runtimes={runtimes.data?.items}
        workspaceId={workspaceId}
        canWrite={canWrite}
        saving={save.isPending}
        onSave={(body) => save.mutate(body)}
      />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <SloCard data={data} canWrite={canWrite} saving={save.isPending} onSave={(body) => save.mutate(body)} />
        <BatchingCard
          data={data}
          canWrite={canWrite}
          saving={save.isPending}
          onSave={(body) => save.mutate(body)}
        />
      </div>
      <RolloutCard
        deploymentId={deploymentId}
        rollout={data.rollout}
        canWrite={canWrite}
        isAdmin={isAdmin}
        onChanged={refresh}
      />
      <LoadTestCard deploymentId={deploymentId} last={data.last_load_test} canWrite={canWrite} onDone={refresh} />
      <AsyncCard deploymentId={deploymentId} slug={slug} />
      <StreamsCard deploymentId={deploymentId} workspaceId={workspaceId} canWrite={canWrite} />
    </div>
  );
}
