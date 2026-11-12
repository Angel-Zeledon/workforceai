/**
 * /workspaces/:wsId/use-cases — gallery of curated, versioned use-case
 * templates. "Use this template" is one call that creates a project, dataset
 * and pipeline from a bundled sample, then opens the pipeline in the Studio.
 *
 * Distinct from /templates (saved experiment configs).
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import {
  Boxes,
  ChartScatter,
  Lightbulb,
  Receipt,
  ShieldAlert,
  UserMinus,
  type LucideIcon,
} from 'lucide-react';
import { useCaseTemplatesApi, type UseCaseTemplate } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';

const ICONS: Record<string, LucideIcon> = {
  'churn-prediction': UserMinus,
  'price-regression': Receipt,
  'credit-default': ShieldAlert,
  'customer-segmentation': ChartScatter,
};

const TASK_LABEL: Record<string, string> = {
  classification: 'Classification',
  regression: 'Regression',
  clustering: 'Clustering',
  anomaly: 'Anomaly detection',
  time_series: 'Time series',
};

const ALERT =
  'rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300';

export function UseCaseTemplates() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [pendingId, setPendingId] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ['use-case-templates'],
    queryFn: () => useCaseTemplatesApi.list(),
  });

  const use = useMutation({
    mutationFn: (templateId: string) => useCaseTemplatesApi.use(wsId, templateId),
    onMutate: (templateId) => setPendingId(templateId),
    onSettled: () => setPendingId(null),
    onSuccess: async (res) => {
      // Only the workspace's lists (projects, data, pipelines, onboarding).
      await qc.invalidateQueries({
        predicate: (q) => JSON.stringify(q.queryKey).includes(wsId),
      });
      navigate(
        `/workspaces/${wsId}/projects/${res.project_id}/pipeline-studio/${res.pipeline_spec_id}`,
      );
    },
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title="Use cases"
        subtitle="Start from a curated template: it creates a project, dataset and pipeline from a bundled sample."
      />

      {use.isError ? (
        <div role="alert" className={ALERT}>
          {errorMessage(use.error)}
        </div>
      ) : null}

      {list.isPending ? (
        <ul
          aria-busy="true"
          aria-label="Loading templates"
          className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3"
        >
          {[0, 1, 2].map((i) => (
            <li
              key={i}
              className="h-56 animate-pulse rounded-xl border border-[#ececef] bg-ink-100 dark:border-ink-800 dark:bg-ink-800"
            />
          ))}
        </ul>
      ) : list.isError ? (
        <div role="alert" className={ALERT}>
          {errorMessage(list.error)}
        </div>
      ) : list.data.length === 0 ? (
        <EmptyState
          icon={Lightbulb}
          title="No templates available"
          description="The server has no use-case templates registered."
        />
      ) : (
        <ul className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {list.data.map((t) => (
            <TemplateCard
              key={t.id}
              template={t}
              busy={pendingId === t.id}
              disabled={use.isPending}
              onUse={() => use.mutate(t.id)}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

function TemplateCard({
  template: t,
  busy,
  disabled,
  onUse,
}: {
  template: UseCaseTemplate;
  busy: boolean;
  disabled: boolean;
  onUse: () => void;
}) {
  const Icon = ICONS[t.id] ?? Lightbulb;
  return (
    <li className="flex flex-col rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
          <Icon className="h-5 w-5" aria-hidden />
        </div>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t.title}</h2>
          <span className="mt-1 inline-block rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-950 dark:text-accent-300">
            {TASK_LABEL[t.task] ?? t.task}
          </span>
        </div>
      </div>
      <p className="mt-3 text-sm text-ink-600 dark:text-ink-300">{t.description}</p>
      <dl className="mt-3 space-y-1 text-xs text-ink-500 dark:text-ink-400">
        <div className="flex gap-1.5">
          <dt className="shrink-0">Sample dataset:</dt>
          <dd className="truncate font-mono">{t.sample_dataset}</dd>
        </div>
        {t.target ? (
          <div className="flex gap-1.5">
            <dt className="shrink-0">Target:</dt>
            <dd className="truncate font-mono">{t.target}</dd>
          </div>
        ) : null}
        <div className="flex gap-1.5">
          <dt className="shrink-0">Algorithms:</dt>
          <dd className="font-mono">{t.algorithms.join(', ')}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="shrink-0">Preprocessing:</dt>
          <dd>
            {t.preprocessing.length === 0
              ? 'None'
              : t.preprocessing.map((s) => s.type.replace(/_/g, ' ')).join(', ')}
          </dd>
        </div>
      </dl>
      <div className="mt-4 flex items-center justify-between gap-2 pt-1">
        <span className="text-xs text-ink-400">v{t.version}</span>
        <Button variant="primary" icon={Boxes} disabled={disabled} onClick={onUse}>
          {busy ? 'Creating…' : 'Use this template'}
        </Button>
      </div>
    </li>
  );
}
