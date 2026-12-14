/** Text and embedding drift of one endpoint: a small chart per signal and the latest verdict. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Waypoints } from 'lucide-react';
import { errorMessage } from '@/api/errors';
import { fleetApi, type EmbeddingDrift, type EmbeddingMetric } from '@/api/fleet';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';
import { HINT } from './fleetUi';

const METRICS: EmbeddingMetric[] = [
  'embedding_centroid_distance',
  'embedding_mmd',
  'text_length_psi',
  'text_token_js',
  'text_oov_rate',
];
const LEVEL_TONE: Record<'no_data' | 'stable' | 'watch' | 'alarm', ChipTone> = {
  no_data: 'neutral',
  stable: 'success',
  watch: 'warn',
  alarm: 'danger',
};

export function EmbeddingDriftCard({ deploymentId }: { deploymentId: string }) {
  const { t } = useTranslation('deploy');
  const [days, setDays] = useState(30);
  const q = useQuery({ queryKey: ['embedding-drift', deploymentId, days], queryFn: () => fleetApi.embeddingDrift(deploymentId, days) });
  const d = q.data;
  return (
    <section className="space-y-2" aria-label={t('fleet.embedding.title')} data-testid="embedding-drift">
      <div className="flex flex-wrap items-center gap-3">
        <h4 className="flex items-center gap-1.5 text-[13px] font-semibold text-ink-900 dark:text-ink-50">
          <Waypoints size={14} aria-hidden className="text-ink-500" />
          <WithHelp id="deploy.embeddingDrift">{t('fleet.embedding.title')}</WithHelp>
        </h4>
        <select
          aria-label={t('fleet.embedding.range')}
          className="input w-auto py-0.5 text-[12px]"
          value={days}
          onChange={(e) => setDays(Number(e.target.value))}
        >
          {[7, 30, 90].map((n) => (
            <option key={n} value={n}>
              {t('fleet.embedding.days', { count: n })}
            </option>
          ))}
        </select>
      </div>
      {q.isLoading && <p className={HINT}>{t('states.loading', { ns: 'common' })}</p>}
      {q.error && <p className="error">{errorMessage(q.error)}</p>}
      {d && !d.configured && <p className={HINT}>{t('fleet.embedding.notConfigured')}</p>}
      {d && d.configured && d.series.length === 0 && <p className={HINT}>{t('fleet.embedding.noWindows')}</p>}
      {d && d.series.length > 0 && (
        <>
          <p className={HINT}>
            {t('fleet.embedding.columns', {
              text: d.text_columns.join(', ') || '-',
              embeddings: d.embedding_columns.join(', ') || '-',
            })}
            {d.latest ? ` · ${t('fleet.embedding.latest', { date: formatDateTime(d.latest.window_start) })}` : ''}
          </p>
          <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {METRICS.filter((m) => d.series.some((p) => p[m] != null)).map((m) => (
              <li key={m} className="rounded-lg border border-[#ececef] px-3 py-2 dark:border-ink-800">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium text-ink-700 dark:text-ink-200">{t(`fleet.embedding.metric.${m}`)}</span>
                  <StatusChip tone={LEVEL_TONE[d.latest?.levels[m] ?? 'no_data']}>
                    {t(`fleet.embedding.level.${d.latest?.levels[m] ?? 'no_data'}`)}
                  </StatusChip>
                </div>
                <Spark data={d} metric={m} label={t(`fleet.embedding.metric.${m}`)} />
              </li>
            ))}
          </ul>
          {d.rules.length > 0 && (
            <p className={HINT}>
              {t('fleet.embedding.rules', { list: d.rules.map((r) => `${r.name} (${r.metric} > ${r.threshold})`).join(', ') })}
            </p>
          )}
        </>
      )}
    </section>
  );
}

/** A line over the windows with the watch and alarm levels as reference lines. */
function Spark({ data, metric, label }: { data: EmbeddingDrift; metric: EmbeddingMetric; label: string }) {
  const pts = data.series.map((p) => p[metric]);
  const nums = pts.filter((v): v is number => v != null);
  const g = data.guide[metric];
  const top = Math.max(g.alarm * 1.2, ...nums) || 1;
  const W = 220;
  const H = 56;
  const x = (i: number) => (pts.length <= 1 ? W / 2 : (i / (pts.length - 1)) * W);
  const y = (v: number) => H - (Math.min(v, top) / top) * (H - 4) - 2;
  const path = pts
    .map((v, i) => (v == null ? null : `${i === 0 || pts[i - 1] == null ? 'M' : 'L'}${x(i).toFixed(1)},${y(v).toFixed(1)}`))
    .filter(Boolean)
    .join(' ');
  const last = nums[nums.length - 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${label}: ${last ?? '-'}`} className="mt-1 h-14 w-full">
      <line x1="0" x2={W} y1={y(g.watch)} y2={y(g.watch)} className="stroke-warn-500" strokeDasharray="3 3" strokeWidth="1" />
      <line x1="0" x2={W} y1={y(g.alarm)} y2={y(g.alarm)} className="stroke-danger-500" strokeDasharray="3 3" strokeWidth="1" />
      <path d={path} fill="none" className="stroke-accent-600" strokeWidth="1.8" />
      {last != null && <circle cx={x(pts.length - 1)} cy={y(last)} r="2.5" className="fill-accent-600" />}
    </svg>
  );
}
