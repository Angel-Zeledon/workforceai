/** Sweeps tab: create a sweep, follow its progress (polled every 2 s while running), read its points and chart. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { GitBranch } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { projectsApi } from '@/api/endpoints';
import { scienceApi, type ScienceCatalog, type ScienceLimits, type Sweep, type SweepDetail } from '@/api/science';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { HeatmapChart } from './HeatmapChart';
import { fmtNum, langOf, loc } from './localized';
import { PlotChart } from './PlotChart';
import { SweepForm, type SweepSeed } from './SweepForm';
import { sweepChart } from './sweepMath';

const ACTIVE = new Set(['queued', 'running']);
export const SWEEP_POLL_MS = 2000;

function Progress({ s }: { s: Sweep }) {
  const { t } = useTranslation('science');
  const pct = s.total > 0 ? Math.min(100, Math.round(((s.done + s.failed) / s.total) * 100)) : 0;
  return (
    <div className="min-w-[10rem]">
      <div className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label={t('sweeps.progress')}>
        <div className="h-full bg-accent-500" style={{ width: `${pct}%` }} />
      </div>
      <p className="mt-0.5 text-[11px] tabular-nums text-ink-500 dark:text-ink-400">{t('sweeps.points', { done: s.done, total: s.total, failed: s.failed })}</p>
    </div>
  );
}

function Detail({ wsId, id, canWrite, onGone }: { wsId: string; id: string; canWrite: boolean; onGone: () => void }) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const qc = useQueryClient();
  const [project, setProject] = useState('');
  const [trackedMsg, setTrackedMsg] = useState(false);
  const q = useQuery({
    queryKey: ['science-sweep', wsId, id],
    queryFn: () => scienceApi.getSweep(wsId, id),
    refetchInterval: (query) => (query.state.data && ACTIVE.has(query.state.data.status) ? SWEEP_POLL_MS : false),
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['science-sweeps', wsId] });
    void qc.invalidateQueries({ queryKey: ['science-sweep', wsId, id] });
  };
  const cancel = useMutation({ mutationFn: () => scienceApi.cancelSweep(wsId, id), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: () => scienceApi.removeSweep(wsId, id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['science-sweeps', wsId] });
      onGone();
    },
  });
  const projects = useQuery({ queryKey: ['projects', wsId], queryFn: () => projectsApi.list(wsId), enabled: canWrite });
  const track = useMutation({ mutationFn: () => scienceApi.trackSweep(wsId, id, { project_id: project }), onSuccess: () => setTrackedMsg(true) });

  if (q.isError) return <RetryErrorCard error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('loading')}</p>;
  const s: SweepDetail = q.data;
  const chart = sweepChart(s, s.output_metric);
  const varied = s.axes.map((a) => a.param);
  const metricKeys = s.output_metric ? [s.output_metric] : [...new Set(s.points.flatMap((p) => Object.keys(p.metrics ?? {})))].slice(0, 4);
  const failure = cancel.error ?? remove.error ?? track.error;

  return (
    <section className="card space-y-4" aria-label={t('sweeps.detail')} data-testid="sweep-detail">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-base font-semibold">{s.name}</h3>
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {s.tool} · {t(`sweeps.methods.${s.method}`)} · {t(`sweeps.backends.${s.backend}`)} · {t(`sweeps.status.${s.status}`)}
          </p>
        </div>
        <Progress s={s} />
      </div>
      {canWrite ? (
        <div className="flex flex-wrap items-center gap-2">
          {ACTIVE.has(s.status) ? (
            <Button disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              {t('sweeps.cancel')}
            </Button>
          ) : null}
          <Button className="text-danger-600 dark:text-danger-400" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {t('sweeps.delete')}
          </Button>
          <div className="min-w-[12rem]">
            <Select aria-label={t('actions.project')} value={project} onChange={setProject} options={[{ value: '', label: t('actions.pickProject') }, ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))]} />
          </div>
          <Button disabled={!project || track.isPending} onClick={() => track.mutate()}>
            {t('actions.trackNow')}
          </Button>
          {trackedMsg ? <span role="status" className="text-sm">{t('sweeps.tracked')}</span> : null}
        </div>
      ) : null}
      {failure ? (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(failure)}
        </p>
      ) : null}
      {chart ? (
        <div data-testid="sweep-chart">{chart.kind === 'plot' ? <PlotChart block={chart.block} /> : <HeatmapChart block={chart.block} />}</div>
      ) : s.output_metric ? (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('sweeps.noChart')}</p>
      ) : (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('sweeps.noMetric')}</p>
      )}
      <div className="max-h-96 overflow-auto rounded-lg border border-ink-200 dark:border-ink-800">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-ink-50 text-ink-600 dark:bg-ink-900 dark:text-ink-300">
            <tr>
              <th className="px-3 py-1.5 text-left font-medium">#</th>
              {varied.map((v) => (
                <th key={v} className="px-3 py-1.5 text-left font-medium">
                  {v}
                </th>
              ))}
              {metricKeys.map((m) => (
                <th key={m} className="px-3 py-1.5 text-left font-medium">
                  {m}
                </th>
              ))}
              <th className="px-3 py-1.5 text-left font-medium">{t('sweeps.pointStatus')}</th>
            </tr>
          </thead>
          <tbody>
            {s.points.map((p) => (
              <tr key={p.index} className="border-t border-ink-100 dark:border-ink-800">
                <td className="px-3 py-1 tabular-nums">{p.index + 1}</td>
                {varied.map((v) => (
                  <td key={v} className="px-3 py-1 tabular-nums">
                    {fmtNum(p.params[v])}
                  </td>
                ))}
                {metricKeys.map((m) => (
                  <td key={m} className="px-3 py-1 tabular-nums">
                    {fmtNum(p.metrics?.[m])}
                  </td>
                ))}
                <td className="px-3 py-1">{p.error ? (lang === 'es' ? p.error.detail_es : p.error.detail) || p.error.code : t(`sweeps.pointStates.${p.status}`)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-ink-500 dark:text-ink-400">{t('sweeps.created', { when: formatDateTime(s.created_at) })}</p>
    </section>
  );
}

export function SweepsTab({
  wsId,
  catalog,
  limits,
  canWrite,
  seed,
  selected,
  onSelect,
}: {
  wsId: string;
  catalog: ScienceCatalog;
  limits: ScienceLimits | undefined;
  canWrite: boolean;
  seed: SweepSeed | null;
  selected: string;
  onSelect: (id: string) => void;
}) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ['science-sweeps', wsId],
    queryFn: () => scienceApi.sweeps(wsId),
    refetchInterval: (query) => (query.state.data?.items.some((s) => ACTIVE.has(s.status)) ? SWEEP_POLL_MS : false),
  });
  const create = useMutation({
    mutationFn: (body: Parameters<typeof scienceApi.createSweep>[1]) => scienceApi.createSweep(wsId, body),
    onSuccess: (s) => {
      void qc.invalidateQueries({ queryKey: ['science-sweeps', wsId] });
      onSelect(s.id);
    },
  });
  const toolTitle = (id: string) => loc(catalog.tools.find((x) => x.id === id)?.title, lang) || id;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 text-sm text-ink-600 dark:text-ink-300">
        <span>{t('sweeps.intro')}</span>
        <HelpTip id="science.sweeps" />
      </div>
      {canWrite ? <SweepForm key={seed ? `${seed.tool}` : 'blank'} catalog={catalog} limits={limits} seed={seed} busy={create.isPending} error={create.error} onCreate={(b) => create.mutate(b)} /> : null}
      {list.isError ? (
        <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} />
      ) : list.isLoading ? (
        <p className="text-sm text-ink-500 dark:text-ink-400" role="status">
          {t('loading')}
        </p>
      ) : (list.data?.items.length ?? 0) === 0 ? (
        <EmptyState icon={GitBranch} title={t('sweeps.emptyTitle')} description={t('sweeps.emptyBody')} />
      ) : (
        <ul className="card divide-y divide-ink-100 dark:divide-ink-800" data-testid="sweep-list">
          {list.data!.items.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold">{s.name}</p>
                <p className="truncate text-xs text-ink-500 dark:text-ink-400">
                  {toolTitle(s.tool)} · {t(`sweeps.status.${s.status}`)} · {formatInteger(s.total)} {t('sweeps.pointsWord')}
                </p>
              </div>
              <Progress s={s} />
              <Button aria-pressed={selected === s.id} onClick={() => onSelect(selected === s.id ? '' : s.id)}>
                {selected === s.id ? t('sweeps.hide') : t('sweeps.open')}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {selected ? <Detail wsId={wsId} id={selected} canWrite={canWrite} onGone={() => onSelect('')} /> : null}
    </div>
  );
}
