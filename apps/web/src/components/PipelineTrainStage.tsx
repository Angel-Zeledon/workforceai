/**
 * Under the review of the Train step: the training of one run of this
 * pipeline (live while it runs, how it was trained afterwards).
 */
import { ArrowUpRight, BarChart3 } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { Run } from '@/api/types';
import { EventLogDrawer } from '@/components/EventLogDrawer';
import { PipelineRunPicker } from '@/components/PipelineRunPicker';
import { RunTrainingPanel } from '@/components/RunTrainingPanel';
import { Button } from '@/components/ui/Button';
import { useRunLinks } from '@/nav/runLinks';
import { useRunResults } from '@/pages/useRunResults';

export function PipelineTrainRun({
  runs,
  runId,
  onRun,
}: {
  runs: readonly Run[];
  runId: string;
  onRun: (runId: string) => void;
}) {
  const { t } = useTranslation('studio');
  const links = useRunLinks();
  const nav = useNavigate();
  const data = useRunResults(runId);
  const [logOpen, setLogOpen] = useState(false);
  const r = data.run.data;
  return (
    <section
      aria-labelledby="train-run-title"
      data-testid="pipeline-train-run"
      className="mt-8 border-t border-[#ececef] pt-5 dark:border-ink-800"
    >
      <div className="mb-3 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <h3 id="train-run-title" className="text-[15px] font-semibold text-ink-900 dark:text-ink-50">
          {t('trainStage.runTitle')}
        </h3>
        <PipelineRunPicker runs={runs} runId={runId} onRun={onRun} />
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Button icon={BarChart3} onClick={() => nav(links.results(runId))}>
          {t('trainStage.seeResults')}
        </Button>
        <Link
          to={`/runs/${runId}?tab=log`}
          className="inline-flex items-center gap-1 text-[13px] font-medium text-accent-700 underline-offset-2 hover:underline dark:text-accent-300 sm:ml-auto"
        >
          {t('resultsStage.openRun')}
          <ArrowUpRight size={14} aria-hidden />
        </Link>
      </div>
      {data.run.isLoading ? (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('states.loading', { ns: 'common' })}
        </p>
      ) : r ? (
        <RunTrainingPanel
          key={runId}
          data={data}
          runId={runId}
          status={r.status}
          error={r.error}
          startedAt={r.started_at ?? r.created_at}
          snapshot={r.snapshot ?? {}}
          onOpenEvents={() => setLogOpen(true)}
        />
      ) : (
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('trainStage.gone')}</p>
      )}
      <EventLogDrawer runId={runId} open={logOpen} onClose={() => setLogOpen(false)} />
    </section>
  );
}
