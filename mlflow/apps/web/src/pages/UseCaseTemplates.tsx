/**
 * /workspaces/:wsId/use-cases — gallery of ready-made use cases. "Try it" is
 * one call that creates a project, a synthetic sample dataset and a pipeline
 * with the column steps already set, then opens the Studio on the Train step;
 * a second click trains. A card opens a detail panel that explains the
 * problem, the data, the recommended steps and models, how to judge the
 * result, and how to bring your own data (with a CSV / XLSX template).
 *
 * Distinct from /templates (saved experiment configs).
 */

import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  ArrowLeft,
  Boxes,
  ChartScatter,
  Clock,
  Download,
  FolderOpen,
  House,
  CalendarDays,
  Lightbulb,
  Package,
  PackageCheck,
  Receipt,
  ScanSearch,
  ShieldAlert,
  Star,
  Target,
  TrendingUp,
  UserMinus,
  UserX,
  type LucideIcon,
} from 'lucide-react';
import {
  useCaseTemplatesApi,
  type UseCaseTemplate,
  type UseCaseUsage,
} from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { ImageUseCaseCard } from '@/components/images/ImageUseCaseCard';
import { useImageCapabilities } from '@/hooks/useImageCapabilities';

const ICONS: Record<string, LucideIcon> = {
  'user-minus': UserMinus,
  'trending-up': TrendingUp,
  'shield-alert': ShieldAlert,
  home: House,
  target: Target,
  'chart-scatter': ChartScatter,
  'scan-search': ScanSearch,
  package: Package,
  'calendar-days': CalendarDays,
  receipt: Receipt,
  'user-x': UserX,
  'package-check': PackageCheck,
  star: Star,
};

const TASK_KEY = {
  classification: 'tasks.classification',
  regression: 'tasks.regression',
  clustering: 'tasks.clustering',
  anomaly: 'tasks.anomaly',
  time_series: 'tasks.time_series',
} as const;

const METRIC_HELP: Record<string, HelpId> = {
  AUC: 'terms.auc',
  MAE: 'terms.mae',
  MASE: 'terms.mase',
  Silhouette: 'terms.silhouette',
};

type T = TFunction<'workspaces'>;

/** Title and one-liner as the API returned them, already in the interface language. */
// eslint-disable-next-line react-refresh/only-export-components
export function templateText(_t: T, tpl: Pick<UseCaseTemplate, 'title' | 'description'>) {
  return { title: tpl.title, description: tpl.description };
}

function algorithmLabel(t: T, task: string, id: string): string {
  return t(`useCases.algorithmNames.${task}.${id}` as 'useCases.title', { defaultValue: id });
}

function stepLabel(t: T, type: string): string {
  return t(`useCases.stepTypes.${type}` as 'useCases.title', { defaultValue: type.replace(/_/g, ' ') });
}

function metricLabel(t: T, metric: string): string {
  return t(`useCases.metricNames.${metric}` as 'useCases.title', { defaultValue: metric });
}

function formatScore(value: number, metric: string, lang: string): string {
  if (metric === 'share_flagged') {
    return new Intl.NumberFormat(lang, { style: 'percent', maximumFractionDigits: 0 }).format(value);
  }
  return new Intl.NumberFormat(lang, {
    maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2,
  }).format(value);
}

const ALERT =
  'rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300';
const CARD = 'rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900';

export function UseCaseTemplates() {
  const { t, i18n } = useTranslation('workspaces');
  const lang = i18n.language?.startsWith('es') ? 'es' : 'en';
  const { wsId = '' } = useParams<{ wsId: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // The API lets every role except viewers create projects.
  const { canWrite } = useWorkspaceAccess(wsId);
  // The photo use case needs the image model on this server; without it the card is hidden.
  const images = useImageCapabilities(wsId);

  const list = useQuery({
    queryKey: ['use-case-templates', lang],
    queryFn: () => useCaseTemplatesApi.list(lang),
  });
  // Which cases already have a project here. A failure only hides the badge.
  const usage = useQuery({
    queryKey: ['use-case-usage', wsId],
    queryFn: () => useCaseTemplatesApi.usage(wsId),
    enabled: Boolean(wsId),
  });

  const open = (u: UseCaseUsage) =>
    navigate(`/workspaces/${wsId}/projects/${u.project_id}/pipeline-studio/${u.pipeline_spec_id}?step=train&welcome=case`);

  const use = useMutation({
    mutationFn: (tpl: UseCaseTemplate) => {
      // Name the project in the interface language (the server defaults to English).
      const { title, description } = templateText(t, tpl);
      return useCaseTemplatesApi.use(wsId, tpl.id, {
        project_name: title,
        pipeline_name: title,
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
        `/workspaces/${wsId}/projects/${res.project_id}/pipeline-studio/${res.pipeline_spec_id}?step=train&welcome=case`,
      );
    },
  });

  const selected = list.data?.find((c) => c.id === selectedId) ?? null;
  const used = usage.data ?? {};

  return (
    <div className="space-y-6">
      <PageHeader title={t('useCases.title')} meta={t('useCases.subtitle')} />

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
          nextStep={{ label: t('useCases.emptyNextStep'), to: `/workspaces/${wsId}/projects?new=project` }}
        />
      ) : selected ? (
        <UseCaseDetail
          template={selected}
          lang={lang}
          busy={pendingId === selected.id}
          disabled={use.isPending || !canWrite}
          existing={used[selected.id]}
          onBack={() => setSelectedId(null)}
          onUse={() => use.mutate(selected)}
          onOpen={(u) => open(u)}
        />
      ) : (
        <ul className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {list.data.map((tpl) => (
            <TemplateCard
              key={tpl.id}
              template={tpl}
              busy={pendingId === tpl.id}
              disabled={use.isPending || !canWrite}
              existing={used[tpl.id]}
              onUse={() => use.mutate(tpl)}
              onOpen={(u) => open(u)}
              onDetails={() => setSelectedId(tpl.id)}
            />
          ))}
          {images.available && <ImageUseCaseCard workspaceId={wsId} disabled={!canWrite} />}
        </ul>
      )}
    </div>
  );
}

/** Try it, or (when the case already has a project) open it / create another. */
function CaseActions({
  template: tpl,
  busy,
  disabled,
  existing,
  onUse,
  onOpen,
}: {
  template: UseCaseTemplate;
  busy: boolean;
  disabled: boolean;
  existing: UseCaseUsage | undefined;
  onUse: () => void;
  onOpen: (u: UseCaseUsage) => void;
}) {
  const { t } = useTranslation('workspaces');
  if (existing) {
    return (
      <>
        <Button
          variant="primary"
          icon={FolderOpen}
          aria-label={t('useCases.openExistingAria', { title: tpl.title })}
          onClick={() => onOpen(existing)}
        >
          {t('useCases.openExisting')}
        </Button>
        <Button
          variant="secondary"
          icon={Boxes}
          disabled={disabled}
          aria-label={t('useCases.createAnotherAria', { title: tpl.title })}
          onClick={onUse}
        >
          {busy ? t('useCases.submitting') : t('useCases.createAnother')}
        </Button>
      </>
    );
  }
  return (
    <Button
      variant="primary"
      icon={Boxes}
      disabled={disabled}
      aria-label={t('useCases.tryItAria', { title: tpl.title })}
      onClick={onUse}
    >
      {busy ? t('useCases.submitting') : t('useCases.tryIt')}
    </Button>
  );
}

function TemplateCard({
  template: tpl,
  busy,
  disabled,
  existing,
  onUse,
  onOpen,
  onDetails,
}: {
  template: UseCaseTemplate;
  busy: boolean;
  disabled: boolean;
  existing: UseCaseUsage | undefined;
  onUse: () => void;
  onOpen: (u: UseCaseUsage) => void;
  onDetails: () => void;
}) {
  const { t } = useTranslation('workspaces');
  const Icon = ICONS[tpl.icon] ?? Lightbulb;
  const taskKey = TASK_KEY[tpl.task as keyof typeof TASK_KEY];
  return (
    <li className={`flex flex-col p-4 ${CARD}`}>
      <div className="flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
          <Icon className="h-5 w-5" aria-hidden />
        </div>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{tpl.title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className="inline-block rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-950 dark:text-accent-300">
              {taskKey ? t(taskKey) : tpl.task}
            </span>
            <span className="inline-flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
              <Clock className="h-3 w-3" aria-hidden />
              {t('useCases.minutes', { count: tpl.minutes })}
            </span>
            {existing ? (
              <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                {t('useCases.alreadyStarted')}
              </span>
            ) : null}
          </div>
        </div>
      </div>
      <p className="mt-3 text-sm text-ink-700 dark:text-ink-200">{tpl.description}</p>
      <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">
        <span className="font-medium">{t('useCases.who')}: </span>
        {tpl.who}
      </p>
      {existing ? (
        // One row, like the other cards: the way in first, the rest compact.
        <div className="mt-auto flex flex-wrap items-center gap-2 pt-4">
          <Button
            variant="primary"
            icon={FolderOpen}
            aria-label={t('useCases.openExistingAria', { title: tpl.title })}
            onClick={() => onOpen(existing)}
          >
            {t('useCases.openExisting')}
          </Button>
          <Button
            variant="ghost"
            className="!px-2 !text-[13px]"
            aria-label={t('useCases.detailsAria', { title: tpl.title })}
            onClick={onDetails}
          >
            {t('useCases.details')}
          </Button>
          <Button
            variant="secondary"
            className="!px-2.5 !text-[13px]"
            disabled={disabled}
            aria-label={t('useCases.createAnotherAria', { title: tpl.title })}
            onClick={onUse}
          >
            {busy ? t('useCases.submitting') : t('useCases.createAnother')}
          </Button>
        </div>
      ) : (
        <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-4">
          <Button variant="ghost" aria-label={t('useCases.detailsAria', { title: tpl.title })} onClick={onDetails}>
            {t('useCases.details')}
          </Button>
          <div className="flex flex-wrap items-center gap-2">
            <CaseActions
              template={tpl}
              busy={busy}
              disabled={disabled}
              existing={existing}
              onUse={onUse}
              onOpen={onOpen}
            />
          </div>
        </div>
      )}
    </li>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className={`p-4 ${CARD}`}>
      <h3 id={id} className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        {title}
      </h3>
      <div className="mt-2 space-y-2 text-sm text-ink-700 dark:text-ink-200">{children}</div>
    </section>
  );
}

function UseCaseDetail({
  template: tpl,
  lang,
  busy,
  disabled,
  existing,
  onBack,
  onUse,
  onOpen,
}: {
  template: UseCaseTemplate;
  lang: string;
  busy: boolean;
  disabled: boolean;
  existing: UseCaseUsage | undefined;
  onBack: () => void;
  onUse: () => void;
  onOpen: (u: UseCaseUsage) => void;
}) {
  const { t } = useTranslation('workspaces');
  const heading = useRef<HTMLHeadingElement>(null);
  const [downloadError, setDownloadError] = useState(false);
  const Icon = ICONS[tpl.icon] ?? Lightbulb;
  const taskKey = TASK_KEY[tpl.task as keyof typeof TASK_KEY];
  const { metric, low, high } = tpl.expected;
  const metricHelp = METRIC_HELP[metric];
  const own = tpl.columns.filter((c) => c.role !== 'id');

  // Move focus to the panel's heading so keyboard and screen-reader users land on it.
  useEffect(() => {
    heading.current?.focus();
  }, [tpl.id]);

  const download = async (format: 'csv' | 'xlsx') => {
    setDownloadError(false);
    try {
      await useCaseTemplatesApi.downloadTemplate(tpl.id, format, lang);
    } catch {
      setDownloadError(true);
    }
  };

  return (
    <article aria-labelledby="use-case-title" className="space-y-4">
      <Button variant="ghost" icon={ArrowLeft} onClick={onBack}>
        {t('useCases.back')}
      </Button>

      <div className={`flex flex-wrap items-start justify-between gap-3 p-4 ${CARD}`}>
        <div className="flex min-w-0 items-start gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600 dark:bg-ink-800 dark:text-accent-400">
            <Icon className="h-5 w-5" aria-hidden />
          </div>
          <div className="min-w-0">
            <h2
              id="use-case-title"
              ref={heading}
              tabIndex={-1}
              className="text-base font-semibold text-ink-900 outline-none dark:text-ink-50"
            >
              {tpl.title}
            </h2>
            <p className="mt-1 text-sm text-ink-600 dark:text-ink-300">{tpl.description}</p>
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
              {taskKey ? t(taskKey) : tpl.task} · {t('useCases.minutes', { count: tpl.minutes })} ·{' '}
              {t('useCases.version', { version: tpl.version })}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CaseActions
            template={tpl}
            busy={busy}
            disabled={disabled}
            existing={existing}
            onUse={onUse}
            onOpen={onOpen}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Section id="uc-problem" title={t('useCases.detail.problem')}>
          <p>{tpl.problem}</p>
          <p className="text-ink-600 dark:text-ink-300">
            <span className="font-medium">{t('useCases.who')}: </span>
            {tpl.who}
          </p>
        </Section>

        <Section id="uc-how" title={t('useCases.detail.how')}>
          <ol className="list-decimal space-y-1 pl-5">
            <li>{t('useCases.detail.how1')}</li>
            <li>{t('useCases.detail.how2')}</li>
            <li>{t('useCases.detail.how3')}</li>
          </ol>
        </Section>
      </div>

      <Section id="uc-data" title={t('useCases.detail.data')}>
        <p>{t('useCases.detail.dataIntro', { name: tpl.sample_dataset })}</p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[32rem] text-left text-xs">
            <caption className="sr-only">{t('useCases.detail.tableAria')}</caption>
            <thead className="text-ink-500 dark:text-ink-400">
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">
                  {t('useCases.detail.columnName')}
                </th>
                <th scope="col" className="py-1 pr-3 font-medium">
                  <WithHelp id="studio.columnOperations">{t('useCases.detail.columnRole')}</WithHelp>
                </th>
                <th scope="col" className="py-1 font-medium">
                  {t('useCases.detail.columnMeaning')}
                </th>
              </tr>
            </thead>
            <tbody>
              {tpl.columns.map((c) => (
                <tr key={c.name} className="border-t border-[#ececef] align-top dark:border-ink-800">
                  <th scope="row" className="py-1.5 pr-3 font-mono font-normal text-ink-900 dark:text-ink-50">
                    {c.name}
                  </th>
                  <td className="py-1.5 pr-3 whitespace-nowrap">
                    {c.role === 'target' ? (
                      <WithHelp id="terms.target">{t('useCases.roles.target')}</WithHelp>
                    ) : (
                      t(`useCases.roles.${c.role}` as 'useCases.title')
                    )}
                  </td>
                  <td className="py-1.5">{c.meaning}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Section id="uc-steps" title={t('useCases.detail.steps')}>
          <p className="text-ink-600 dark:text-ink-300">
            <WithHelp id="studio.preprocessing">{t('useCases.detail.stepsIntro')}</WithHelp>
          </p>
          <ul className="space-y-2">
            {tpl.steps.map((s) => (
              <li key={s.id}>
                <span className="font-medium">{stepLabel(t, s.type)}</span>{' '}
                <span className="font-mono text-xs text-ink-500 dark:text-ink-400">
                  {t('useCases.detail.onColumns', { columns: s.columns.join(', ') })}
                </span>
                <span className="block text-ink-600 dark:text-ink-300">{s.why}</span>
              </li>
            ))}
          </ul>
        </Section>

        <div className="space-y-4">
          <Section id="uc-models" title={t('useCases.detail.models')}>
            <p className="font-medium">
              <WithHelp id="studio.algorithms">
                {tpl.algorithms.map((a) => algorithmLabel(t, tpl.task, a)).join(', ')}
              </WithHelp>
            </p>
            <p className="text-ink-600 dark:text-ink-300">{tpl.models_why}</p>
          </Section>

          <Section id="uc-metric" title={t('useCases.detail.metric')}>
            <p className="font-medium">
              {metricHelp ? (
                <span className="inline-flex items-center gap-1">
                  {metricLabel(t, metric)}
                  <HelpTip id={metricHelp} />
                </span>
              ) : (
                metricLabel(t, metric)
              )}
            </p>
            <p className="text-ink-600 dark:text-ink-300">{tpl.metric_why}</p>
            <p className="rounded-lg bg-accent-50 px-3 py-2 text-accent-800 dark:bg-ink-800 dark:text-accent-300">
              {metric === 'share_flagged'
                ? t('useCases.detail.expectedFlagged', {
                    low: formatScore(low, metric, lang),
                    high: formatScore(high, metric, lang),
                  })
                : t('useCases.detail.expected', {
                    metric: metricLabel(t, metric),
                    low: formatScore(low, metric, lang),
                    high: formatScore(high, metric, lang),
                  })}
              <span className="mt-0.5 block text-xs text-ink-500 dark:text-ink-400">
                {t('useCases.detail.expectedNote')}
              </span>
            </p>
          </Section>
        </div>
      </div>

      <Section id="uc-result" title={t('useCases.detail.result')}>
        <p>{tpl.result_use}</p>
      </Section>

      <Section id="uc-own" title={t('useCases.detail.own')}>
        <p>{tpl.own_data}</p>
        <p>
          <span className="font-medium">{t('useCases.detail.ownColumns')}: </span>
          <span className="font-mono text-xs">{own.map((c) => c.name).join(', ')}</span>
        </p>
        <p className="text-ink-600 dark:text-ink-300">
          {tpl.target
            ? t('useCases.detail.ownTarget', { target: tpl.target })
            : t('useCases.detail.ownNoTarget')}{' '}
          {t('useCases.detail.downloadHint')}
        </p>
        <div className="flex flex-wrap gap-2 pt-1">
          <Button variant="secondary" icon={Download} onClick={() => void download('csv')}>
            {t('useCases.detail.downloadCsv')}
          </Button>
          <Button variant="secondary" icon={Download} onClick={() => void download('xlsx')}>
            {t('useCases.detail.downloadXlsx')}
          </Button>
        </div>
        {downloadError ? (
          <p role="alert" className="text-sm text-red-700 dark:text-red-300">
            {t('useCases.detail.downloadError')}
          </p>
        ) : null}
      </Section>
    </article>
  );
}
