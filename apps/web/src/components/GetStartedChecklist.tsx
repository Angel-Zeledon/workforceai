/**
 * "Get started" checklist for the workspace home. Every step ticks itself
 * from real API data (data sources, pipeline specs, runs, a succeeded run).
 */

import { useState } from 'react';
import type { ComponentType } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { Check, Database, GitBranch, LineChart, Play, Sparkles } from 'lucide-react';

import { errorMessage } from '@/api/client';
import {
  dataSourcesApi,
  experimentsApi,
  pipelineSpecsApi,
  projectsApi,
  runsApi,
  sampleDatasetsApi,
} from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { SampleDatasetsBrowserModal } from '@/components/SampleDatasetsBrowserModal';

const DISMISS_KEY = 'pycaret.getStarted.dismissed';

function readDismissed(wsId: string): boolean {
  try {
    return window.localStorage.getItem(`${DISMISS_KEY}.${wsId}`) === '1';
  } catch {
    return false;
  }
}

interface GetStartedProgress {
  loading: boolean;
  datasets: number;
  pipelines: number;
  runs: number;
  succeededRunId: string | null;
  firstProjectId: string | null;
  firstSpecId: string | null;
}

/** Derive checklist progress from live data. */
function useGetStartedProgress(wsId: string): GetStartedProgress {
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId,
  });
  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: !!wsId,
  });
  const projectIds = (projects.data ?? []).map((p) => p.id);
  const specs = useQuery({
    queryKey: ['get-started', 'specs', wsId, projectIds.join(',')],
    queryFn: async () =>
      (
        await Promise.all(
          projectIds.map((id) => pipelineSpecsApi.listForProject(id).catch(() => [])),
        )
      ).flat(),
    enabled: projects.data !== undefined,
  });
  const runs = useQuery({
    queryKey: ['get-started', 'runs', wsId, projectIds.join(',')],
    queryFn: async () => {
      const exps = (
        await Promise.all(projectIds.map((id) => experimentsApi.list(id).catch(() => [])))
      ).flat();
      return (
        await Promise.all(exps.map((e) => runsApi.listForExperiment(e.id).catch(() => [])))
      ).flat();
    },
    enabled: projects.data !== undefined,
  });

  const succeeded = (runs.data ?? []).find((r) => r.status === 'succeeded');
  return {
    loading: sources.isLoading || projects.isLoading || specs.isLoading || runs.isLoading,
    datasets: sources.data?.length ?? 0,
    pipelines: specs.data?.length ?? 0,
    runs: runs.data?.length ?? 0,
    succeededRunId: succeeded?.id ?? null,
    firstProjectId: projects.data?.[0]?.id ?? null,
    firstSpecId: specs.data?.[0]?.id ?? null,
  };
}

interface Step {
  key: string;
  title: string;
  hint: string;
  done: boolean;
  to: string;
  icon: ComponentType<{ className?: string }>;
}

export function GetStartedChecklist({ wsId }: { wsId: string }) {
  const progress = useGetStartedProgress(wsId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [dismissed, setDismissed] = useState(() => readDismissed(wsId));
  const [browseOpen, setBrowseOpen] = useState(false);

  const sample = useMutation({
    mutationFn: () => sampleDatasetsApi.quickstart(wsId),
    onSuccess: async (res) => {
      await qc.invalidateQueries();
      navigate(
        `/workspaces/${wsId}/projects/${res.project_id}/pipeline-studio/${res.pipeline_spec_id}`,
      );
    },
  });

  if (progress.loading || dismissed) return null;

  const projectBase = progress.firstProjectId
    ? `/workspaces/${wsId}/projects/${progress.firstProjectId}`
    : `/workspaces/${wsId}`;
  const studio = progress.firstSpecId
    ? `${projectBase}/pipeline-studio/${progress.firstSpecId}`
    : `${projectBase}/pipeline-studio`;

  const steps: Step[] = [
    {
      key: 'dataset',
      title: 'Upload a dataset',
      hint: 'Bring a CSV or connect a source.',
      done: progress.datasets > 0,
      to: `/workspaces/${wsId}/datasets`,
      icon: Database,
    },
    {
      key: 'pipeline',
      title: 'Build a pipeline',
      hint: 'Chain preprocessing steps visually.',
      done: progress.pipelines > 0,
      to: `${projectBase}/pipeline-studio`,
      icon: GitBranch,
    },
    {
      key: 'train',
      title: 'Train algorithms',
      hint: 'Pick models and start a run.',
      done: progress.runs > 0,
      to: studio,
      icon: Play,
    },
    {
      key: 'review',
      title: 'Review results',
      hint: 'Compare models and metrics.',
      done: progress.succeededRunId !== null,
      to: progress.succeededRunId ? `/runs/${progress.succeededRunId}/results` : studio,
      icon: LineChart,
    },
  ];
  const doneCount = steps.filter((s) => s.done).length;
  if (doneCount === steps.length) return null;

  const dismiss = () => {
    setDismissed(true);
    try {
      window.localStorage.setItem(`${DISMISS_KEY}.${wsId}`, '1');
    } catch {
      /* storage unavailable: dismissal lasts for this view only */
    }
  };

  return (
    <Card
      header={
        <>
          <span className="flex-1">Get started</span>
          <span className="text-xs font-normal tabular-nums text-ink-500">
            {doneCount} of {steps.length} complete
          </span>
        </>
      }
    >
      <ol className="space-y-1" aria-label="Get started checklist">
        {steps.map((s) => (
          <li key={s.key}>
            <Link
              to={s.to}
              className="group flex items-center gap-3 rounded-[9px] px-2 py-2 transition-colors hover:bg-ink-50 dark:hover:bg-ink-800/40"
            >
              <span
                data-testid={`step-${s.key}`}
                data-done={s.done}
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border ${
                  s.done
                    ? 'border-accent-600 bg-accent-600 text-white'
                    : 'border-ink-300 text-ink-400 dark:border-ink-600'
                }`}
              >
                {s.done ? (
                  <Check className="h-3.5 w-3.5" aria-hidden />
                ) : (
                  <s.icon className="h-3.5 w-3.5" aria-hidden />
                )}
              </span>
              <span className="min-w-0 flex-1">
                <span
                  className={`block text-sm font-medium ${
                    s.done ? 'text-ink-500 line-through' : 'text-ink-900 dark:text-ink-50'
                  }`}
                >
                  {s.title}
                  {s.done ? <span className="sr-only"> (done)</span> : null}
                </span>
                <span className="block truncate text-xs text-ink-500">{s.hint}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>

      {progress.datasets === 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
          <Button
            variant="primary"
            icon={Sparkles}
            disabled={sample.isPending}
            onClick={() => sample.mutate()}
          >
            {sample.isPending ? 'Creating sample project...' : 'Try a sample dataset'}
          </Button>
          <Button variant="ghost" onClick={() => setBrowseOpen(true)}>
            Browse samples
          </Button>
          {sample.error ? (
            <p role="alert" className="w-full text-xs text-danger-600">
              {errorMessage(sample.error)}
            </p>
          ) : null}
        </div>
      ) : null}
      <div className="mt-2 flex justify-end">
        <Button variant="ghost" onClick={dismiss}>
          Dismiss
        </Button>
      </div>
      {browseOpen ? (
        <SampleDatasetsBrowserModal
          workspaceId={wsId}
          open={browseOpen}
          onClose={() => setBrowseOpen(false)}
        />
      ) : null}
    </Card>
  );
}
