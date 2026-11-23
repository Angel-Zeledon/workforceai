/**
 * Results step of a pipeline: the models of one of its runs (chosen among all
 * of them), compare, forecast, and any model opened in place. Nothing here
 * leaves the pipeline, except the link to the run's own page.
 */
import { ArrowLeft, ArrowUpRight, BarChart3, Rocket, Settings2 } from 'lucide-react';
import { Suspense, lazy } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { Run } from '@/api/types';
import { PipelineRunPicker } from '@/components/PipelineRunPicker';
import { StageBlocked } from '@/components/StageBlocked';
import { StageHeading } from '@/components/StageHeading';
import type { StageKey } from '@/components/stageBar.helpers';
import { Button } from '@/components/ui/Button';
import { Tabs, type TabItem } from '@/components/ui/Tabs';
import { useRunLinks } from '@/nav/runLinks';
import { useUrlTab } from '@/nav/useUrlTab';
import { ForecastPanel } from '@/pages/ForecastWorkbench';
import { RunLeaderboard } from '@/pages/RunResults';
import { TrialComparePanel } from '@/pages/TrialCompare';
import { useRunResults } from '@/pages/useRunResults';

const TrialView = lazy(() => import('@/pages/TrialDetail').then((m) => ({ default: m.TrialView })));

type ResultsTab = 'leaderboard' | 'compare' | 'forecast';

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
  const { items, best, task, run } = data;
  const tabs: TabItem<ResultsTab>[] = [
    { value: 'leaderboard', label: tr('runPage.tabs.leaderboard'), badge: items.length || undefined },
    { value: 'compare', label: tr('runPage.tabs.compare') },
    ...(task === 'time_series' ? [{ value: 'forecast' as const, label: tr('runPage.tabs.forecast') }] : []),
  ];
  const tab = useUrlTab<ResultsTab>({ tabs, 'aria-label': t('resultsStage.tabsAria') });

  const modelId = params.get('model');
  const model = modelId ? items.find((x) => x.id === modelId) : undefined;
  // A model that is gone (deleted, another run) falls back to the list.
  if (modelId && (model || data.trials.isLoading)) {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Button icon={ArrowLeft} onClick={() => nav(links.results(runId))}>
            {t('resultsStage.back')}
          </Button>
          <h2
            id="results-stage-title"
            tabIndex={-1}
            data-stage-heading
            className="text-[13px] text-ink-600 focus:outline-none dark:text-ink-300"
          >
            {t('resultsStage.modelOf', { model: model ? data.nameOf(model) : '' })}
          </h2>
        </div>
        <Suspense fallback={<p role="status" className="text-[13px] text-ink-500">{tr('trialDetail.loading')}</p>}>
          <TrialView key={modelId} runId={runId} trialId={modelId} />
        </Suspense>
      </div>
    );
  }

  const previous = runs.find((r) => r.id !== runId && r.status === 'succeeded')?.id ?? null;
  return (
    <>
      <StageHeading id="results-stage-title" title={t('resultsStage.title')} lead={t('resultsStage.lead')}>
        <PipelineRunPicker runs={runs} runId={runId} onRun={onRun} />
      </StageHeading>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {best && (
          <Button variant="primary" icon={Rocket} onClick={() => onDeploy(best.id)}>
            {t('resultsStage.deployBest')}
          </Button>
        )}
        <Button icon={Settings2} onClick={() => nav(links.training(runId))}>
          {tr('runState.seeHowTrained')}
        </Button>
        <Link
          to={`/runs/${runId}`}
          className="inline-flex items-center gap-1 text-[13px] font-medium text-accent-700 underline-offset-2 hover:underline dark:text-accent-300 sm:ml-auto"
        >
          {t('resultsStage.openRun')}
          <ArrowUpRight size={14} aria-hidden />
        </Link>
      </div>
      <Tabs {...tab.tabsProps} />
      <div {...tab.panelProps} className="mt-4">
        {tab.value === 'leaderboard' && (
          <RunLeaderboard
            data={data}
            previousRunId={previous}
            onCompare={(a, b) => nav(links.compare(runId, a, b))}
          />
        )}
        {tab.value === 'compare' && <TrialComparePanel data={data} />}
        {tab.value === 'forecast' && <ForecastPanel runId={runId} succeeded={run.data?.status === 'succeeded'} />}
      </div>
    </>
  );
}
