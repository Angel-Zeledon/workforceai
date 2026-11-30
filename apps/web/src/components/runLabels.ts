/** Words for runs in lists: their number in the pipeline, the model that won, the metric. */
import { useTranslation } from 'react-i18next';
import { metricSlug } from '@/pages/runResults.helpers';
import { useModelNames } from '@/hooks/useModelNames';

/** Position of a run among all runs of its pipeline (`runs` newest first): the first one trained is 1. */
export function runNumber(runs: readonly { id: string }[], runId: string): number | null {
  const i = runs.findIndex((r) => r.id === runId);
  return i < 0 ? null : runs.length - i;
}

export function useRunLabels() {
  const { t } = useTranslation('runs');
  const { resolve } = useModelNames();
  const tt = t as unknown as (key: string, o?: { defaultValue: string }) => string;
  return {
    metricName: (k: string) => tt(`metricNames.${metricSlug(k)}`, { defaultValue: k }),
    /** `rf@auto` becomes "Random Forest Classifier (Automática)"; `lr@base` just the name. */
    bestName: (id: string | null | undefined, name: string | null | undefined): string | null => {
      if (name && name.includes('@')) {
        const [base, recipe] = name.split('@') as [string, string];
        const human = resolve(id ?? base, null) ?? resolve(base, null) ?? base;
        if (recipe === 'base') return human;
        return `${human} (${recipe === 'auto' ? t('recipes.auto') : recipe})`;
      }
      return resolve(id, name);
    },
  };
}
