/**
 * Leaderboard insights of a run: three recommendations (most accurate, fast
 * and accurate, best to deploy), cross-validation vs holdout, training time,
 * prediction time and size per model, the accuracy-vs-speed frontier, the
 * search log, and a side-by-side compare of two to six models.
 */

import { useQuery } from '@tanstack/react-query';
import { Award, GitCompare, Rocket, Zap } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { automlApi, type InsightRow, type Recommendation, type RecommendationKind } from '@/api/automl';
import { errorMessage } from '@/api/client';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatBytes, formatDecimal, formatDuration, formatPercent } from '@/i18n/format';
import { frontierFigure, MAX_COMPARE, MIN_COMPARE, togglePick } from './automl.helpers';
import { ModelCompare } from './ModelCompare';
import { SearchLogPanel } from './SearchLogPanel';

const help = (key: string) => `automl.${key}` as HelpId;
const ICON: Record<RecommendationKind, typeof Award> = {
  most_accurate: Award,
  fast_accurate: Zap,
  deployment: Rocket,
};

export interface LeaderboardInsightsProps {
  runId: string;
  /** Show only when the run has trials to compare. */
  enabled?: boolean;
}

export function LeaderboardInsights({ runId, enabled = true }: LeaderboardInsightsProps) {
  const { t } = useTranslation('automl');
  const [metric, setMetric] = useState<string | null>(null);
  const [picks, setPicks] = useState<string[]>([]);
  const [comparing, setComparing] = useState(false);
  const q = useQuery({
    queryKey: ['automl', 'insights', runId, metric],
    queryFn: () => automlApi.insights(runId, metric),
    enabled,
  });
  const data = q.data;
  const byId = useMemo(() => new Map((data?.rows ?? []).map((r) => [r.trial_id, r])), [data]);
  if (!enabled) return null;
  if (q.isLoading) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('loading')}</p>;
  if (q.error) {
    return (
      <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
        {errorMessage(q.error)}
      </p>
    );
  }
  if (!data || data.rows.length === 0) return null;

  const hasLatency = data.rows.some((r) => r.latency_ms_1k != null);
  const figure = frontierFigure(data.rows, {
    x: t('insights.latencyAxis'),
    y: data.metric ?? '',
    frontier: t('insights.frontier'),
    others: t('insights.others'),
  });
  const nameOf = (id: string) => byId.get(id)?.name ?? id;

  return (
    <section className="space-y-3" data-testid="automl-insights" aria-label={t('insights.title')}>
      <Card
        header={
          <>
            <span className="inline-flex items-center gap-1.5">
              {t('insights.recommendations')}
              <HelpTip id={help('recommend')} />
            </span>
            {data.metrics.length > 1 && (
              <span className="ml-auto flex items-center gap-2 text-[12.5px] font-normal">
                <div className="flex items-center gap-1">
                  <label htmlFor="automl-metric">{t('insights.metric')}</label>
                  <HelpTip id="analysis.runMetric" />
                </div>
                <Select
                  id="automl-metric"
                  className="w-40"
                  value={data.metric ?? ''}
                  options={data.metrics.map((m) => ({ value: m, label: m }))}
                  onChange={setMetric}
                />
              </span>
            )}
          </>
        }
      >
        <ul className="grid grid-cols-1 gap-2 md:grid-cols-3">
          {data.recommendations.map((r) => (
            <RecommendationCard key={r.kind} rec={r} name={nameOf(r.trial_id)} runId={runId} />
          ))}
        </ul>
        {data.recommendations.length === 0 && (
          <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('insights.noRecommendations')}</p>
        )}
      </Card>

      <Card
        className="overflow-hidden"
        header={
          <>
            <span className="inline-flex items-center gap-1.5">{t('insights.title')}</span>
            <span className="ml-auto flex items-center gap-2">
              <span className="text-[12px] font-normal text-ink-500 dark:text-ink-400">
                {t('insights.pickHint', { min: MIN_COMPARE, max: MAX_COMPARE })}
              </span>
              <Button
                icon={GitCompare}
                disabled={picks.length < MIN_COMPARE}
                onClick={() => setComparing(true)}
              >
                {t('compare.open', { n: picks.length })}
              </Button>
            </span>
          </>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[12.5px]">
            <thead className="text-ink-500 dark:text-ink-400">
              <tr>
                <th className="py-1 pr-2" aria-label={t('compare.pick')} />
                <th className="py-1 pr-3">{t('insights.col.model')}</th>
                <th className="py-1 pr-3">
                  <span className="inline-flex items-center gap-1">
                    {t('insights.col.cv')}
                    <HelpTip id={help('cvHoldout')} />
                  </span>
                </th>
                <th className="py-1 pr-3">{t('insights.col.holdout')}</th>
                <th className="py-1 pr-3">{t('insights.col.train')}</th>
                <th className="py-1 pr-3">
                  <span className="inline-flex items-center gap-1">
                    {t('insights.col.latency')}
                    <HelpTip id={help('latency')} />
                  </span>
                </th>
                <th className="py-1 pr-3">{t('insights.col.size')}</th>
                <th className="py-1">{t('insights.col.notes')}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <Row
                  key={r.trial_id}
                  r={r}
                  runId={runId}
                  checked={picks.includes(r.trial_id)}
                  canPick={picks.includes(r.trial_id) || picks.length < MAX_COMPARE}
                  onPick={() => setPicks((p) => togglePick(p, r.trial_id))}
                />
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {hasLatency && (
        <Card
          header={
            <span className="inline-flex items-center gap-1.5">
              {t('insights.frontierTitle')}
              <HelpTip id={help('frontier')} />
            </span>
          }
        >
          <PlotlyFigure figure={figure} />
        </Card>
      )}

      <SearchLogPanel runId={runId} />
      {comparing && <ModelCompare runId={runId} trialIds={picks} onClose={() => setComparing(false)} />}
    </section>
  );
}

function RecommendationCard({ rec, name, runId }: { rec: Recommendation; name: string; runId: string }) {
  const { t } = useTranslation('automl');
  const tt = (t as unknown) as (key: string, options?: Record<string, unknown>) => string;
  const Icon = ICON[rec.kind];
  return (
    <li
      data-testid={`rec-${rec.kind}`}
      className="rounded-[10px] border border-[#ececef] p-3 text-[12.5px] dark:border-ink-800"
    >
      <p className="flex items-center gap-1.5 font-semibold text-ink-900 dark:text-ink-50">
        <Icon className="h-4 w-4 text-accent-600 dark:text-accent-400" aria-hidden />
        {t(`insights.rec.${rec.kind}`)}
      </p>
      <Link
        to={`/runs/${runId}/trials/${rec.trial_id}`}
        className="mt-1 block text-[13px] font-medium text-accent-700 hover:underline dark:text-accent-400"
      >
        <span data-i18n-ignore>{name}</span>
      </Link>
      <p className="mt-1 text-ink-600 dark:text-ink-300">
        {tt(`insights.reason.${rec.reason}`, {
          score: formatDecimal(rec.params.score),
          gap: formatDecimal(rec.params.gap_pct, 2),
          speedup: formatDecimal(rec.params.speedup, 1),
          holdout: formatDecimal(rec.params.holdout),
        })}
      </p>
    </li>
  );
}

function Row({
  r,
  runId,
  checked,
  canPick,
  onPick,
}: {
  r: InsightRow;
  runId: string;
  checked: boolean;
  canPick: boolean;
  onPick: () => void;
}) {
  const { t } = useTranslation('automl');
  const notes: string[] = [];
  if (r.overfit) notes.push(t('insights.note.overfit'));
  if (r.warnings) notes.push(t('insights.note.warnings'));
  if (!r.full_data && r.sample != null) notes.push(t('insights.note.sample', { share: formatPercent(r.sample, 0) }));
  if (r.frontier_latency) notes.push(t('insights.note.frontier'));
  if (r.promoted) notes.push(t('insights.note.promoted'));
  return (
    <tr className="border-t border-[#f1f1f3] dark:border-ink-800">
      <td className="py-1.5 pr-2">
        <Checkbox
          checked={checked}
          disabled={!canPick}
          onChange={onPick}
          aria-label={t('compare.pickModel', { name: r.name })}
        />
      </td>
      <td className="py-1.5 pr-3 font-medium">
        <Link to={`/runs/${runId}/trials/${r.trial_id}`} className="hover:underline">
          <span data-i18n-ignore>{r.name}</span>
        </Link>
      </td>
      <td className="py-1.5 pr-3 tabular-nums">{formatDecimal(r.cv)}</td>
      <td className="py-1.5 pr-3 tabular-nums">{formatDecimal(r.holdout)}</td>
      <td className="py-1.5 pr-3 tabular-nums">{formatDuration(r.train_ms)}</td>
      <td className="py-1.5 pr-3 tabular-nums">
        {r.latency_ms_1k == null ? '-' : `${formatDecimal(r.latency_ms_1k, 1)} ms`}
      </td>
      <td className="py-1.5 pr-3 tabular-nums">{formatBytes(r.size_bytes)}</td>
      <td className="py-1.5 text-ink-600 dark:text-ink-300">{notes.join(' · ')}</td>
    </tr>
  );
}
