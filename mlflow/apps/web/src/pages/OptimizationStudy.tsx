/** One optimization study: progress, best settings, charts, trials table and controls. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { hpoApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { HpoTrial } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatNumber } from '@/i18n/format';
import { StatusPill } from '@/pages/Optimization';
import { CurvesPlot, HistoryPlot, ParallelPlot, ParetoPlot } from '@/pages/HpoCharts';
import { useConfirmAction } from '@/components/useConfirmAction';

export function ImportanceBars({ importance }: { importance: Record<string, number> }) {
  const { t } = useTranslation('hpo');
  const rows = Object.entries(importance).sort((a, b) => b[1] - a[1]);
  if (rows.length === 0) return <p className="text-sm text-ink-500">{t('detail.importanceEmpty')}</p>;
  return (
    <ul className="space-y-1.5 text-sm">
      {rows.map(([name, v]) => (
        <li key={name} className="grid grid-cols-[8rem_1fr_3rem] items-center gap-2">
          <span className="truncate">{name}</span>
          <span className="h-2 rounded bg-ink-100 dark:bg-ink-800">
            <span className="block h-2 rounded bg-brand-600" style={{ width: `${Math.round(v * 100)}%` }} />
          </span>
          <span className="text-right tabular-nums">{formatNumber(v, { maximumFractionDigits: 2 })}</span>
        </li>
      ))}
    </ul>
  );
}

function TrialsTable({ trials }: { trials: HpoTrial[] }) {
  const { t } = useTranslation('hpo');
  const keys = [...new Set(trials.flatMap((r) => Object.keys(r.params)))];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="text-left text-xs text-ink-500">
          <tr>
            <th>{t('detail.col.number')}</th>
            <th>{t('detail.col.state')}</th>
            <th>{t('detail.col.value')}</th>
            {keys.map((k) => (
              <th key={k}>{k}</th>
            ))}
            <th>{t('detail.col.feasible')}</th>
          </tr>
        </thead>
        <tbody>
          {trials.map((r) => (
            <tr key={r.id} className="border-t border-ink-100 dark:border-ink-800">
              <td>{r.number}</td>
              <td>{t(`detail.state.${r.state}`)}</td>
              <td className="tabular-nums">
                {r.values ? r.values.map((v) => formatNumber(v, { maximumFractionDigits: 4 })).join(' / ') : '-'}
              </td>
              {keys.map((k) => (
                <td key={k}>{r.params[k] === undefined ? '' : String(r.params[k])}</td>
              ))}
              <td>{r.state === 'complete' ? (r.feasible ? t('detail.yes') : t('detail.no')) : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function OptimizationStudy() {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('hpo');
  const { wsId = '', projectId = '', studyId = '' } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const access = useWorkspaceAccess(wsId);
  const [more, setMore] = useState(10);
  const study = useQuery({
    queryKey: ['hpo', 'study', studyId],
    queryFn: () => hpoApi.get(studyId),
    refetchInterval: (q) => (['queued', 'running'].includes(q.state.data?.status ?? '') ? 3000 : false),
  });
  const live = ['queued', 'running'].includes(study.data?.status ?? '');
  const trials = useQuery({
    queryKey: ['hpo', 'trials', studyId, study.data?.counts.total, study.data?.status],
    queryFn: () => hpoApi.trials(studyId),
    enabled: !!study.data,
  });
  const analysis = useQuery({
    queryKey: ['hpo', 'analysis', studyId, study.data?.counts.complete, study.data?.status],
    queryFn: () => hpoApi.analysis(studyId),
    enabled: !!study.data,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['hpo'] });
  const cancel = useMutation({ mutationFn: () => hpoApi.cancel(studyId), onSuccess: refresh });
  const resume = useMutation({
    mutationFn: () => hpoApi.resume(studyId, (study.data?.counts.total ?? 0) + more),
    onSuccess: refresh,
  });
  const train = useMutation({ mutationFn: () => hpoApi.trainBest(studyId), onSuccess: refresh });
  const remove = useMutation({
    mutationFn: () => hpoApi.remove(studyId),
    onSuccess: () => nav(`/workspaces/${wsId}/projects/${projectId}/optimization`),
  });
  const s = study.data;
  if (!s) return null;
  const error = [cancel, resume, train, remove].find((m) => m.isError)?.error;
  const max = s.spec?.budget.max_trials ?? s.counts.total;
  const multi = s.objectives.length > 1;
  const finished = s.counts.complete + s.counts.pruned + s.counts.fail;
  const stop = s.stop_reason ? ` - ${t(`stop.${s.stop_reason}` as 'stop.max_trials', { defaultValue: s.stop_reason })}` : '';
  return (
    <>
      {dialog}
    <div className="space-y-4">
      <Link className="text-sm text-brand-600 hover:underline" to={`/workspaces/${wsId}/projects/${projectId}/optimization`}>
        {t('detail.back')}
      </Link>
      <SectionHeader
        title={
          <span className="inline-flex items-center gap-2">
            {s.name} <StatusPill status={s.status} />
          </span>
        }
        description={`${t('detail.progress', { done: finished, max })}${stop}`}
        action={
          access.canWrite ? (
            <div className="flex flex-wrap items-center gap-2">
              {live || s.status === 'created' ? (
                <Button onClick={() => ask({ kind: 'stop', onConfirm: () => cancel.mutate() })} disabled={cancel.isPending}>
                  {t('detail.cancel')}
                </Button>
              ) : (
                <>
                  <input
                    type="number"
                    min={1}
                    aria-label={t('detail.resumeBy')}
                    className="w-16 rounded-md border border-ink-200 bg-white px-1.5 py-1 text-sm dark:border-ink-700 dark:bg-ink-900"
                    value={more}
                    onChange={(e) => setMore(Number(e.target.value))}
                  />
                  <Button onClick={() => resume.mutate()} disabled={resume.isPending}>
                    {t('detail.resume')}
                  </Button>
                  <Button onClick={() => ask({ kind: 'delete', onConfirm: () => remove.mutate() })} disabled={remove.isPending}>
                    {t('detail.delete')}
                  </Button>
                </>
              )}
              {s.kind === 'model' && s.best && !multi ? (
                <Button variant="primary" onClick={() => train.mutate()} disabled={train.isPending}>
                  {t('detail.train')}
                </Button>
              ) : null}
            </div>
          ) : undefined
        }
      />
      {error ? (
        <p role="alert" className="text-sm text-red-600">
          {errorMessage(error)}
        </p>
      ) : null}
      {train.isSuccess ? <p className="text-sm text-emerald-700">{t('detail.trained')}</p> : null}
      {s.error_code ? (
        <p role="alert" className="text-sm text-red-600">
          {t('detail.error', { code: s.error_code })}
        </p>
      ) : null}
      {s.final_trial ? (
        <Link className="text-sm text-brand-600 hover:underline" to={`/runs/${s.final_trial.run_id}/trials/${s.final_trial.id}`}>
          {t('detail.openModel')}
        </Link>
      ) : null}
      <div className="grid gap-4 md:grid-cols-2">
        <Card header={t('detail.best')}>
          {s.best ? (
            <div className="space-y-2 text-sm">
              <p className="text-2xl font-semibold tabular-nums">
                {formatNumber(s.best.value, { maximumFractionDigits: 4 })}{' '}
                <span className="text-sm font-normal text-ink-500">{s.objectives[0]?.metric}</span>
              </p>
              <p className="text-xs text-ink-500">{t('detail.params')}</p>
              <dl className="grid grid-cols-2 gap-x-3 gap-y-0.5">
                {Object.entries(s.best.params).map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt className="text-ink-500">{k}</dt>
                    <dd>{String(v)}</dd>
                  </div>
                ))}
              </dl>
            </div>
          ) : (
            <p className="text-sm text-ink-500">{multi ? t('detail.pareto') : t('detail.noBest')}</p>
          )}
        </Card>
        <Card header={<span className="inline-flex items-center gap-1">{t('detail.importance')} <HelpTip id="runs.hpoImportance" /></span>}>
          <ImportanceBars importance={analysis.data?.importance ?? {}} />
        </Card>
      </div>
      <Card header={<span className="inline-flex items-center gap-1">{t('detail.history')} <HelpTip id="analysis.hpoHistory" /></span>}>
        <HistoryPlot history={analysis.data?.history ?? []} metric={s.objectives[0]?.metric} />
      </Card>
      {multi && analysis.data ? (
        <Card header={<span className="inline-flex items-center gap-1">{t('detail.pareto')} <HelpTip id="runs.hpoPareto" /></span>}>
          <div className="space-y-3">
            <ParetoPlot trials={trials.data ?? []} front={analysis.data.best} objectives={s.objectives} />
            <TrialsTable trials={analysis.data.best} />
          </div>
        </Card>
      ) : null}
      {analysis.data && analysis.data.curves.length > 0 ? (
        <Card header={<span className="inline-flex items-center gap-1">{t('detail.curves')} <HelpTip id="runs.hpoCurves" /></span>}>
          <CurvesPlot curves={analysis.data.curves} metric={s.objectives[0]?.metric} />
        </Card>
      ) : null}
      {analysis.data && analysis.data.parallel.rows.length > 0 ? (
        <Card header={<span className="inline-flex items-center gap-1">{t('detail.parallel')} <HelpTip id="runs.hpoParallel" /></span>}>
          <ParallelPlot
            parallel={analysis.data.parallel}
            maximize={(s.objectives[0]?.direction ?? 'maximize') === 'maximize'}
            metric={s.objectives[0]?.metric ?? ''}
            logParams={(s.spec?.space ?? []).filter((p) => p.log).map((p) => p.name)}
          />
        </Card>
      ) : null}
      <Card header={<span className="inline-flex items-center gap-1">{t('detail.trialsTitle')} <HelpTip id="analysis.hpoTrial" /></span>}>
        <TrialsTable trials={trials.data ?? []} />
      </Card>
      {s.kind === 'external' ? (
        <Card header={t('detail.usage')}>
          <p className="text-sm">{t('detail.usageBody')}</p>
        </Card>
      ) : null}
    </div>
    </>
  );
}
