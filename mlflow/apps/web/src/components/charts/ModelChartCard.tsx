/** One model's card in the Charts grid: name, recipe, main metric, rank, and its chart. */
import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Maximize2, Trophy } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { RecipeChip } from '@/components/RecipeChip';
import type { ResultTrial } from '@/pages/runResults.helpers';
import { formatMetric } from '@/pages/runResults.helpers';
import { TrialChart } from './TrialChart';
import { useInView } from './useInView';

export interface ModelChartCardProps {
  runId: string;
  trial: ResultTrial;
  name: string;
  kind: string;
  kindTitle: string;
  rank: number;
  isBest: boolean;
  showRecipe: boolean;
  /** Main metric of the run (engine name and display label). */
  metric: { name: string; label: string } | null;
  href: string;
  onEnlarge: () => void;
}

export function ModelChartCard({
  runId,
  trial,
  name,
  kind,
  kindTitle,
  rank,
  isBest,
  showRecipe,
  metric,
  href,
  onEnlarge,
}: ModelChartCardProps) {
  const { t } = useTranslation('runs');
  const [el, setEl] = useState<HTMLElement | null>(null);
  const inView = useInView(el);
  // Fetch once the card has been near the screen; draw only while it is near.
  const seen = useRef(false);
  if (inView) seen.current = true;
  const value = metric ? trial.metrics[metric.name] : undefined;
  return (
    <li
      ref={setEl}
      data-testid="chart-card"
      className="flex min-w-0 flex-col rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900"
    >
      <div className="flex items-start gap-2 border-b border-[#f1f1f3] px-3 py-2 dark:border-ink-800">
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-[13px] font-semibold text-ink-900 dark:text-ink-50">
            <Link to={href} className="hover:text-accent-600" title={t('charts.openModel', { model: name })}>
              {name}
            </Link>
            {showRecipe && !trial.is_baseline && <RecipeChip recipe={trial.recipe} />}
            {isBest && (
              <Trophy
                role="img"
                aria-label={t('runResults.bestModel')}
                className="ml-1.5 inline h-3.5 w-3.5 text-accent-600"
              />
            )}
          </h3>
          <p className="mt-0.5 font-mono text-[11.5px] tabular-nums text-ink-500 dark:text-ink-400">
            {t('charts.rank', { rank })}
            {metric && value != null ? ` · ${metric.label} ${formatMetric(value)}` : ''}
          </p>
        </div>
        <button
          type="button"
          onClick={onEnlarge}
          aria-label={t('charts.enlargeAria', { chart: kindTitle, model: name })}
          className="shrink-0 rounded p-1 text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50"
        >
          <Maximize2 className="h-4 w-4" />
        </button>
      </div>
      <div className="p-2">
        <TrialChart
          runId={runId}
          trialId={trial.id}
          kind={kind}
          model={name}
          enabled={seen.current}
          render={inView}
        />
      </div>
    </li>
  );
}
