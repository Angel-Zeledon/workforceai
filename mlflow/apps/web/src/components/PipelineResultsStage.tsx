/**
 * Results step of a pipeline: the models of one of its runs (chosen among all
 * of them), compare, forecast, and any model opened in place. Nothing here
 * leaves the pipeline, except the link to the run's own page.
 */
import { ArrowLeft, BarChart3, Rocket, Settings2 } from 'lucide-react';
import { Suspense, lazy, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { Run } from '@/api/types';
import { CommentsPanel } from '@/components/CommentsPanel';
import { PipelineRunPicker } from '@/components/PipelineRunPicker';
import { RunExplainerCard } from '@/components/RunExplainerCard';
import { PromotedPipelinesSection } from '@/components/RunExtras';
import { RunResultsHeader } from '@/components/RunResultsHeader';
import { RunTrainingPanel } from '@/components/RunTrainingPanel';
import { useLlmVs } from '@/components/llmvs/helpers';
import { LlmVsPanel } from '@/components/llmvs/LlmVsPanel';
import { StageBlocked } from '@/components/StageBlocked';
import { StageHeading } from '@/components/StageHeading';
import type { StageKey } from '@/components/stageBar.helpers';
import { Button } from '@/components/ui/Button';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { useRunLinks } from '@/nav/runLinks';
import { useUrlTab } from '@/nav/useUrlTab';
import { RunsComparePanel } from '@/components/RunsComparePanel';
import { RunChartsPanel } from '@/components/charts/RunChartsPanel';
import { ForecastPanel } from '@/pages/ForecastWorkbench';
import { RunLeaderboard } from '@/pages/RunResults';
import { TrialComparePanel } from '@/pages/TrialCompare';
import { defaultRunTab, useRunResults } from '@/pages/useRunResults';

const TrialView = lazy(() => import('@/pages/TrialDetail').then((m) => ({ default: m.TrialView })));

type ResultsTab = 'leaderboard' | 'compare' | 'runs' | 'charts' | 'log' | 'comments' | 'forecast' | 'llm';

export interface PipelineResultsStageProps {
  /** Runs of this pipeline (every version), newest first. */
  runs: readonly Run[];
  runId: string | null;
  onRun: (runId: string) => void;
  onGo: (stage: StageKey) => void;
  /** Opens Deploy with this model chosen. */
  onDeploy: (trialId: string) => void;
}

export function PipelineResultsStage(props: PipelineResultsStageProps) {
  const { t } = useTranslation('studio');
  const { runId, onGo } = props;
  return (
    <section aria-labelledby="results-stage-title">
      {runId ? (
        <RunResultsBody key={runId} {...props} runId={runId} />
      ) : (
        <>
          <StageHeading id="results-stage-title" title={t('resultsStage.title')} lead={t('resultsStage.lead')} />
          <StageBlocked
            icon={BarChart3}
            title={t('resultsStage.noneTitle')}
            body={t('resultsStage.noneBody')}
            action={t('resultsStage.goTrain')}
            onAction={() => onGo('train')}
          />
        </>
      )}
    </section>
  );
}

function RunResultsBody({
  runs,
  runId,
  onRun,
  onDeploy,
}: PipelineResultsStageProps & { runId: string }) {
  const { t } = useTranslation('studio');
  const { t: tr } = useTranslation('runs');
  const links = useRunLinks();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const data = useRunResults(runId);
  const llmVs = useLlmVs(runId);
  const { items, best, task, run, unranked } = data;
  const tabs: TabItem<ResultsTab>[] = [
    { value: 'leaderboard', label: tr('runPage.tabs.leaderboard'), badge: items.length || undefined },
    { value: 'compare', label: tr('runPage.tabs.compare') },
    ...(runs.filter((r) => r.status === 'succeeded').length > 1
      ? [{ value: 'runs' as const, label: t('runsCompare.tab') }]
      : []),
    { value: 'charts', label: tr('runPage.tabs.charts') },
    { value: 'log', label: tr('runPage.tabs.log') },
    { value: 'comments', label: tr('runPage.tabs.comments') },
    ...(llmVs.data?.has_candidates ? [{ value: 'llm' as const, label: t('llmvs.tab') }] : []),
    ...(task === 'time_series' ? [{ value: 'forecast' as const, label: tr('runPage.tabs.forecast') }] : []),
  ];
  const [logOpen, setLogOpen] = useState(false);
  const tab = useUrlTab<ResultsTab>({
    tabs,
    defaultValue: defaultRunTab(run.data?.status) as ResultsTab,
    'aria-label': t('resultsStage.tabsAria'),
  });
  const r = run.data;

  const modelId = params.get('model');
  const model = modelId ? items.find((x) => x.id === modelId) : undefined;
  // A model that is gone (deleted, another run) falls back to the list.
  if (modelId && (model || data.trials.isLoading)) {
    return (
      <div className="space-y-4">
        <h2 id="results-stage-title" tabIndex={-1} data-stage-heading className="sr-only">
          {t('resultsStage.modelOf', { model: model ? data.nameOf(model) : '' })}
        </h2>
        <Button icon={ArrowLeft} onClick={() => nav(links.results(runId))}>
          {t('resultsStage.back')}
        </Button>
        <Suspense fallback={<p role="status" className="text-[13px] text-ink-500">{tr('trialDetail.loading')}</p>}>
          <TrialView key={modelId} runId={runId} trialId={modelId} />
        </Suspense>
      </div>
    );
  }

  if (run.isError && !run.data) {
    return (
      <>
        <StageHeading id="results-stage-title" title={t('resultsStage.title')} lead={t('resultsStage.lead')}>
          <PipelineRunPicker runs={runs} runId={runId} onRun={onRun} />
        </StageHeading>
        <RetryErrorCard
          title={t('resultsStage.runsError')}
          error={run.error}
          onRetry={() => void run.refetch()}
        />
      </>
    );
  }
  const previous = runs.find((r) => r.id !== runId && r.status === 'succeeded')?.id ?? null;
  return (
    <>
      <StageHeading id="results-stage-title" title={t('resultsStage.title')} lead={t('resultsStage.lead')}>
        <PipelineRunPicker runs={runs} runId={runId} onRun={onRun} />
      </StageHeading>
      <RunResultsHeader data={data} logOpen={logOpen} onLogOpen={setLogOpen} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {best && (
          <Button icon={Rocket} onClick={() => onDeploy(best.id)}>
            {unranked ? t('resultsStage.deployOne') : t('resultsStage.deployBest')}
          </Button>
        )}
        {run.data?.status === 'succeeded' && (
          <Button icon={Settings2} onClick={() => nav(links.training(runId))}>
            {tr('runState.seeHowTrained')}
          </Button>
        )}
      </div>
      <Tabs {...tab.tabsProps} />
      <div {...tab.panelProps} className="mt-4">
        {tab.value === 'leaderboard' && (
          <div className="space-y-5">
            <RunLeaderboard
              data={data}
              previousRunId={previous}
              onCompare={(a, b) => nav(links.compare(runId, a, b))}
            />
            {r?.status === 'succeeded' && <RunExplainerCard runId={runId} />}
            {r?.status === 'succeeded' && r.workspace_id && (
              <PromotedPipelinesSection runId={runId} workspaceId={r.workspace_id} />
            )}
          </div>
        )}
        {tab.value === 'log' && r && (
          <RunTrainingPanel
            data={data}
            runId={runId}
            status={r.status}
            error={r.error}
            startedAt={r.started_at ?? r.created_at}
            snapshot={(r.snapshot ?? {}) as Record<string, unknown>}
            onOpenEvents={() => setLogOpen(true)}
          />
        )}
        {tab.value === 'comments' && r && (
          <CommentsPanel target="run" targetId={runId} projectId={r.project_id} />
        )}
        {tab.value === 'compare' && <TrialComparePanel data={data} />}
        {tab.value === 'runs' && <RunsComparePanel runs={runs} runId={runId} />}
        {tab.value === 'charts' && <RunChartsPanel data={data} />}
        {tab.value === 'llm' && <LlmVsPanel runId={runId} />}
        {tab.value === 'forecast' && <ForecastPanel runId={runId} succeeded={run.data?.status === 'succeeded'} />}
      </div>
    </>
  );
}
