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
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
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
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { WithHelp } from '@/components/ui/HelpTip';

const ICONS: Record<string, LucideIcon> = {
  'churn-prediction': UserMinus,
  'price-regression': Receipt,
  'credit-default': ShieldAlert,
  'customer-segmentation': ChartScatter,
};

const TASK_KEY = {
  classification: 'tasks.classification',
  regression: 'tasks.regression',
  clustering: 'tasks.clustering',
  anomaly: 'tasks.anomaly',
  time_series: 'tasks.time_series',
} as const;

type T = TFunction<'workspaces'>;

/** Title and one-liner in the interface language; the API's English is the fallback for new templates. */
// eslint-disable-next-line react-refresh/only-export-components
export function templateText(t: T, tpl: Pick<UseCaseTemplate, 'id' | 'title' | 'description'>) {
  return {
    title: t(`useCases.items.${tpl.id}.title` as 'useCases.title', { defaultValue: tpl.title }),
    description: t(`useCases.items.${tpl.id}.description` as 'useCases.title', {
      defaultValue: tpl.description,
    }),
  };
}

function algorithmLabel(t: T, task: string, id: string): string {
  return t(`useCases.algorithmNames.${task}.${id}` as 'useCases.title', { defaultValue: id });
}

function stepLabel(t: T, type: string): string {
  return t(`useCases.stepTypes.${type}` as 'useCases.title', { defaultValue: type.replace(/_/g, ' ') });
}

const ALERT =
  'rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300';

export function UseCaseTemplates() {
  const { t } = useTranslation('workspaces');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [pendingId, setPendingId] = useState<string | null>(null);
  // The API lets every role except viewers create projects.
  const { canWrite } = useWorkspaceAccess(wsId);

  const list = useQuery({
    queryKey: ['use-case-templates'],
    queryFn: () => useCaseTemplatesApi.list(),
  });

  const use = useMutation({
    mutationFn: (tpl: UseCaseTemplate) => {
      // Name the project in the interface language (the server defaults to English).
      const { title, description } = templateText(t, tpl);
      return useCaseTemplatesApi.use(wsId, tpl.id, {
        project_name: title,
        pipeline_name: `${title} v${tpl.version}`,
        description: t('useCases.projectDescription', { title, description }),
      });
    },
    onMutate: (tpl) => setPendingId(tpl.id),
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
        title={t('useCases.title')}
        meta={t('useCases.subtitle')}
      />

      {!canWrite ? (
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('useCases.readOnly')}</p>
      ) : null}

      {use.isError ? (
        <div role="alert" className={ALERT}>
          {errorMessage(use.error)}
        </div>
      ) : null}

      {list.isPending ? (
        <ul
          aria-busy="true"
          aria-label={t('useCases.loadingAria')}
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
          title={t('useCases.emptyTitle')}
          description={t('useCases.emptyBody')}
          nextStep={{ label: t('useCases.emptyNextStep'), to: `/workspaces/${wsId}?new=project` }}
        />
      ) : (
        <ul className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {list.data.map((tpl) => (
            <TemplateCard
              key={tpl.id}
              template={tpl}
              busy={pendingId === tpl.id}
              disabled={use.isPending || !canWrite}
              onUse={() => use.mutate(tpl)}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

function TemplateCard({
  template: tpl,
  busy,
  disabled,
  onUse,
}: {
  template: UseCaseTemplate;
  busy: boolean;
  disabled: boolean;
  onUse: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const Icon = ICONS[tpl.id] ?? Lightbulb;
  const taskKey = TASK_KEY[tpl.task as keyof typeof TASK_KEY];
  const text = templateText(t, tpl);
  return (
    <li className="flex flex-col rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
          <Icon className="h-5 w-5" aria-hidden />
        </div>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{text.title}</h2>
          <span className="mt-1 inline-block rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-950 dark:text-accent-300">
            {taskKey ? t(taskKey) : tpl.task}
          </span>
        </div>
      </div>
      <p className="mt-3 text-sm text-ink-600 dark:text-ink-300">{text.description}</p>
      <dl className="mt-3 space-y-1 text-xs text-ink-500 dark:text-ink-400">
        <div className="flex gap-1.5">
          <dt className="shrink-0">{t('useCases.sampleDataset')}</dt>
          <dd className="truncate font-mono">{tpl.sample_dataset}</dd>
        </div>
        {tpl.target ? (
          <div className="flex gap-1.5">
            <dt className="shrink-0">
              <WithHelp id="terms.target">{t('useCases.target')}</WithHelp>
            </dt>
            <dd className="truncate font-mono">{tpl.target}</dd>
          </div>
        ) : null}
        <div className="flex gap-1.5">
          <dt className="shrink-0">
            <WithHelp id="studio.algorithms">{t('useCases.algorithms')}</WithHelp>
          </dt>
          <dd>{tpl.algorithms.map((a) => algorithmLabel(t, tpl.task, a)).join(', ')}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt className="shrink-0">
            <WithHelp id="studio.preprocessing">{t('useCases.preprocessing')}</WithHelp>
          </dt>
          <dd>
            {tpl.preprocessing.length === 0
              ? t('states.none', { ns: 'common' })
              : tpl.preprocessing.map((s) => stepLabel(t, s.type)).join(', ')}
          </dd>
        </div>
      </dl>
      <div className="mt-4 flex items-center justify-between gap-2 pt-1">
        <span className="text-xs text-ink-500 dark:text-ink-400">{t('useCases.version', { version: tpl.version })}</span>
        <Button variant="primary" icon={Boxes} disabled={disabled} onClick={onUse}>
          {busy ? t('useCases.submitting') : t('useCases.submit')}
        </Button>
      </div>
    </li>
  );
}
