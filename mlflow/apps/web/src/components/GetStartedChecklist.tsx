/**
 * "Get started" checklist for the workspace home. Every step ticks itself
 * from real API data (data sources, pipeline specs, runs, a succeeded run).
 */

import { useState } from 'react';
import type { ComponentType } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router-dom';
import { Check, Database, GitBranch, LineChart, Play, Sparkles } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { errorMessage } from '@/api/client';
import { onboardingApi, sampleDatasetsApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { SampleDatasetsBrowserModal } from '@/components/SampleDatasetsBrowserModal';

const DISMISS_KEY = 'pycaret.getStarted.dismissed';

function readDismissed(wsId: string): boolean {
  try {
    return window.localStorage.getItem(`${DISMISS_KEY}.${wsId}`) === '1';
  } catch {
    return false;
  }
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
  const { t } = useTranslation('workspaces');
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [dismissed, setDismissed] = useState(() => readDismissed(wsId));
  const onboarding = useQuery({
    queryKey: ['onboarding', wsId],
    queryFn: () => onboardingApi.get(wsId),
    enabled: !!wsId && !dismissed,
  });
  const progress = onboarding.data;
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

  // Viewers cannot create projects or samples; the checklist would only dead-end.
  if (dismissed || !canWrite) return null;
  if (onboarding.isError) {
    return (
      <Card header={t('checklist.title')}>
        <p role="alert" className="text-sm text-danger-600">
          {t('checklist.loadError', { error: errorMessage(onboarding.error) })}
        </p>
        <div className="mt-2">
          <Button onClick={() => void onboarding.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
        </div>
      </Card>
    );
  }
  if (!progress) return null;

  const projectBase = progress.first_project_id
    ? `/workspaces/${wsId}/projects/${progress.first_project_id}`
    : `/workspaces/${wsId}`;
  const studio = progress.first_pipeline_spec_id
    ? `${projectBase}/pipeline-studio/${progress.first_pipeline_spec_id}`
    : `${projectBase}/pipeline-studio`;

  const steps: Step[] = [
    {
      key: 'dataset',
      title: t('checklist.datasetTitle'),
      hint: t('checklist.datasetHint'),
      done: progress.datasets > 0,
      to: `/workspaces/${wsId}/datasets`,
      icon: Database,
    },
    {
      key: 'pipeline',
      title: t('checklist.pipelineTitle'),
      hint: t('checklist.pipelineHint'),
      done: progress.pipelines > 0,
      to: `${projectBase}/pipeline-studio`,
      icon: GitBranch,
    },
    {
      key: 'train',
      title: t('checklist.trainTitle'),
      hint: t('checklist.trainHint'),
      done: progress.runs > 0,
      to: studio,
      icon: Play,
    },
    {
      key: 'review',
      title: t('checklist.reviewTitle'),
      hint: t('checklist.reviewHint'),
      done: progress.succeeded_run_id !== null,
      to: progress.succeeded_run_id ? `/runs/${progress.succeeded_run_id}?tab=leaderboard` : studio,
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
          <span className="flex-1">{t('checklist.title')}</span>
          <span className="text-xs font-normal tabular-nums text-ink-500">
            {t('checklist.progress', { done: doneCount, total: steps.length })}
          </span>
        </>
      }
    >
      <ol className="space-y-1" aria-label={t('checklist.listAria')}>
        {steps.map((s) => (
          <li key={s.key}>
            <Link
              to={s.to}
              className="group flex items-center gap-3 rounded-[9px] px-2 py-1.5 transition-colors hover:bg-ink-50 dark:hover:bg-ink-800/40"
            >
              <span
                data-testid={`step-${s.key}`}
                data-done={s.done}
                className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border ${
                  s.done
                    ? 'border-accent-600 bg-accent-600 text-white'
                    : 'border-ink-500 text-ink-500 dark:border-ink-500 dark:text-ink-400'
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
                    s.done ? 'text-ink-500 dark:text-ink-400 line-through' : 'text-ink-900 dark:text-ink-50'
                  }`}
                >
                  {s.title}
                  {s.done ? <span className="sr-only"> {t('checklist.doneSr')}</span> : null}
                </span>
                {s.done ? null : (
                  <span className="block truncate text-xs text-ink-500">{s.hint}</span>
                )}
              </span>
            </Link>
          </li>
        ))}
      </ol>

      {progress.pipelines === 0 ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[#f1f1f3] pt-3 dark:border-ink-800">
          <Button
            variant="primary"
            icon={Sparkles}
            disabled={sample.isPending}
            onClick={() => sample.mutate()}
          >
            {sample.isPending ? t('checklist.sampleSubmitting') : t('checklist.sampleSubmit')}
          </Button>
          <Button variant="ghost" onClick={() => setBrowseOpen(true)}>
            {t('checklist.browseSamples')}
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
          {t('checklist.dismiss')}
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
