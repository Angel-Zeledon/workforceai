/**
 * The first thing on a model's page after its numbers: its main charts, drawn
 * right away (no picker, no tab to find), with a way to every other chart.
 */
import { useTranslation } from 'react-i18next';
import { chartKindsFor } from './chartKinds';
import { TrialChart } from './TrialChart';
import { useKindTitle } from './useKindTitle';

/** How many charts the model page draws before "see all". */
export const KEY_CHART_COUNT = 4;

/** The kinds drawn up front: the task's grid kinds this model can make, in grid order. */
export function keyChartKinds(task: string | null | undefined, available: readonly string[]): string[] {
  const offered = chartKindsFor(task);
  const can = new Set(available);
  const kinds = available.length ? offered.filter((k) => can.has(k)) : offered;
  return kinds.slice(0, KEY_CHART_COUNT);
}

export function ModelKeyCharts({
  runId,
  trialId,
  task,
  availablePlots,
  model,
  onSeeAll,
}: {
  runId: string;
  trialId: string;
  task: string | null | undefined;
  availablePlots: readonly string[];
  model: string;
  onSeeAll: () => void;
}) {
  const { t } = useTranslation('runs');
  const kindTitle = useKindTitle();
  const kinds = keyChartKinds(task, availablePlots);
  if (kinds.length === 0) return null;
  const total = availablePlots.length;
  return (
    <section aria-labelledby="model-key-charts" data-testid="model-key-charts">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="model-key-charts" className="h-section">
          {t('charts.keyTitle')}
        </h2>
        {total > kinds.length && (
          <button
            type="button"
            onClick={onSeeAll}
            className="text-[12.5px] font-medium text-accent-700 hover:underline dark:text-accent-300"
          >
            {t('charts.seeAll', { count: total })}
          </button>
        )}
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {kinds.map((kind) => (
          <figure
            key={kind}
            className="rounded-xl border border-ink-200 bg-white p-3 dark:border-ink-800 dark:bg-ink-900"
          >
            <figcaption className="mb-1 text-[13px] font-medium text-ink-800 dark:text-ink-100">
              {kindTitle(kind)}
            </figcaption>
            <TrialChart runId={runId} trialId={trialId} kind={kind} model={model} height={300} />
          </figure>
        ))}
      </div>
    </section>
  );
}
