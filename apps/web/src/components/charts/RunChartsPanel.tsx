/**
 * The run's Charts tab: one chart kind for every model that trained, in
 * leaderboard order, so the models can be compared by eye even when they did
 * not win. Cards load as they scroll into view, a few requests at a time.
 */
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { BarChart3 } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { useRunLinks } from '@/nav/runLinks';
import { useUrlState } from '@/nav/useUrlState';
import { runUsesRecipes } from '@/components/recipes.helpers';
import { metricSlug } from '@/pages/runResults.helpers';
import type { RunResultsData } from '@/pages/useRunResults';
import { chartKindsFor, resolveChartKind } from './chartKinds';
import { ModelChartCard } from './ModelChartCard';
import { TrialChart } from './TrialChart';
import { useKindTitle } from './useKindTitle';

export function RunChartsPanel({ data }: { data: RunResultsData }) {
  const { t } = useTranslation('runs');
  const links = useRunLinks();
  const kindTitle = useKindTitle();
  const { params, patch } = useUrlState();
  const { runId, task, ranked, items, nameOf, best, primary, trials } = data;
  const kinds = chartKindsFor(task);
  const kind = resolveChartKind(task, params.get('kind'));
  const [big, setBig] = useState<string | null>(null);

  const models = useMemo(() => ranked.filter((x) => x.status === 'succeeded' && x.has_artifact), [ranked]);
  const metricLabel = useMemo(() => {
    if (!primary) return null;
    const tt = t as unknown as (key: string, o: { defaultValue: string }) => string;
    return { name: primary, label: tt(`metricNames.${metricSlug(primary)}`, { defaultValue: primary }) };
  }, [primary, t]);
  const bigTrial = big ? models.find((x) => x.id === big) : undefined;

  if (trials.isLoading) {
    return <p className="py-6 text-sm text-ink-500 dark:text-ink-400">{t('runResults.loading')}</p>;
  }
  if (!kind || models.length === 0) {
    return (
      <div className="flex flex-col items-center gap-2 py-10 text-center text-sm text-ink-500 dark:text-ink-400">
        <BarChart3 className="h-6 w-6" aria-hidden />
        <p>{kind ? t('charts.noModels') : t('charts.noKinds')}</p>
      </div>
    );
  }
  const usesRecipes = runUsesRecipes(items);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <label htmlFor="charts-kind" className="text-[13px] font-medium text-ink-800 dark:text-ink-100">
          {t('charts.kind')}
        </label>
        <Select
          id="charts-kind"
          className="w-full sm:w-72"
          value={kind}
          onChange={(v) => patch({ kind: v })}
          options={kinds.map((k) => ({ value: k, label: kindTitle(k) }))}
        />
        <HelpTip id="runs.charts" />
        <p className="text-[12.5px] text-ink-500 dark:text-ink-400 sm:ml-auto">
          {t('charts.count', { count: models.length })}
        </p>
      </div>
      <ul
        aria-label={t('charts.listAria', { chart: kindTitle(kind) })}
        className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3"
      >
        {models.map((trial, i) => (
          <ModelChartCard
            key={`${kind}:${trial.id}`}
            runId={runId}
            trial={trial}
            name={nameOf(trial)}
            kind={kind}
            kindTitle={kindTitle(kind)}
            rank={i + 1}
            isBest={best?.id === trial.id}
            showRecipe={usesRecipes}
            metric={metricLabel}
            href={links.model(runId, trial.id)}
            onEnlarge={() => setBig(trial.id)}
          />
        ))}
      </ul>
      <Dialog
        open={!!bigTrial}
        onClose={() => setBig(null)}
        size="xl"
        title={bigTrial ? `${kindTitle(kind)} · ${nameOf(bigTrial)}` : ''}
      >
        {bigTrial && (
          <TrialChart
            runId={runId}
            trialId={bigTrial.id}
            kind={kind}
            model={nameOf(bigTrial)}
            height={480}
            hideToolbar={false}
          />
        )}
      </Dialog>
    </div>
  );
}
