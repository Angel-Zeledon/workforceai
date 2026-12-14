/**
 * "Check on new data": pick a labelled dataset, score the model with it in the
 * background and read the verdict, the business view and the input drift.
 * Retraining goes through a confirmation and never promotes anything.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, RefreshCw, ShieldCheck, Upload } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import {
  backtestApi,
  type Backtest,
  type BacktestPreflight,
  type BacktestTarget,
  type RetrainMode,
} from '@/api/backtest';
import { dataSourcesApi } from '@/api/endpoints';
import { errorMessage, localizeCode } from '@/api/errors';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDecimal, formatInteger, formatPercent } from '@/i18n/format';
import { BacktestLimits } from './BacktestLimits';
import {
  VERDICT_TONE,
  canRetrain,
  isActive,
  isFraction,
  targetKey,
  warningParams,
} from './backtest.helpers';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

export interface BacktestPanelProps {
  target: BacktestTarget;
  workspaceId: string | null | undefined;
  canWrite: boolean;
  /** A deployment that is not active cannot be scored. */
  disabled?: boolean;
}

function num(metric: string, v: number | null | undefined): string {
  if (v == null) return '-';
  return isFraction(metric) ? formatPercent(v, 1) : formatDecimal(v, 3);
}

export function BacktestPanel({ target, workspaceId, canWrite, disabled }: BacktestPanelProps) {
  const { t } = useTranslation('monitoring');
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const qc = useQueryClient();
  const key = targetKey(target);
  const fileRef = useRef<HTMLInputElement>(null);
  const [dataSourceId, setDataSourceId] = useState('');
  const [outcome, setOutcome] = useState('');
  const [positive, setPositive] = useState('');
  const [jobId, setJobId] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [mode, setMode] = useState<RetrainMode>('combined');

  const sources = useQuery({
    queryKey: ['backtest', 'sources', workspaceId],
    queryFn: () => dataSourcesApi.list(workspaceId!),
    enabled: !!workspaceId,
  });
  const history = useQuery({
    queryKey: ['backtest', key, 'list'],
    queryFn: () => backtestApi.list(target),
    retry: false,
  });
  useEffect(() => {
    if (jobId === null && history.data?.length) setJobId(history.data[0].id);
  }, [history.data, jobId]);

  const job = useQuery({
    queryKey: ['backtest', 'job', jobId],
    queryFn: () => backtestApi.get(jobId!),
    enabled: !!jobId,
    refetchInterval: (q) => (isActive(q.state.data) ? 1500 : false),
  });
  const data: Backtest | undefined = job.data;

  const upload = useMutation({
    mutationFn: (file: File) =>
      dataSourcesApi.uploadCsv(workspaceId!, file, file.name.replace(/\.csv$/i, '')),
    onSuccess: (ds) => {
      setDataSourceId(ds.id);
      if (fileRef.current) fileRef.current.value = '';
      void qc.invalidateQueries({ queryKey: ['backtest', 'sources', workspaceId] });
    },
  });
  const start = useMutation({
    mutationFn: () =>
      backtestApi.start(target, {
        data_source_id: dataSourceId,
        ...(outcome.trim() ? { target: outcome.trim() } : {}),
        ...(positive.trim() ? { positive_class: positive.trim() } : {}),
      }),
    onSuccess: (created) => {
      setJobId(created.id);
      qc.setQueryData(['backtest', 'job', created.id], created);
      void qc.invalidateQueries({ queryKey: ['backtest', key, 'list'] });
    },
  });
  const preflight = useQuery({
    queryKey: ['backtest', key, 'preflight', dataSourceId, outcome.trim()],
    queryFn: () =>
      backtestApi.preflight(target, {
        data_source_id: dataSourceId,
        ...(outcome.trim() ? { target: outcome.trim() } : {}),
      }),
    enabled: canWrite && !!dataSourceId,
    retry: false,
    staleTime: 60_000,
  });
  const pre = preflight.data;
  const retrain = useMutation({
    mutationFn: (args: { confirm: boolean; mode: RetrainMode }) =>
      backtestApi.retrain(jobId!, args.confirm, args.mode),
    onSuccess: (r) => {
      if (r.status === 'started') {
        setConfirming(false);
        void qc.invalidateQueries({ queryKey: ['backtest', 'job', jobId] });
        void qc.invalidateQueries({ queryKey: ['backtest', key, 'list'] });
      }
    },
  });

  const options = useMemo(
    () => [
      { value: '', label: t('backtest.pickDataset') },
      ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name })),
    ],
    [sources.data, t],
  );
  const busy = isActive(data) || start.isPending;
  const canStart =
    canWrite && !disabled && !!dataSourceId && !busy && !preflight.isLoading && pre?.ok !== false;
  const result = data?.status === 'succeeded' ? (data.result ?? null) : null;
  const v = result?.verdict;

  return (
    <Card
      header={
        <>
          <ShieldCheck className="h-4 w-4 text-ink-500" aria-hidden />
          {t('backtest.title')}
          <HelpTip id="deploy.backtestVerdict" />
        </>
      }
    >
      <div className="space-y-3" data-testid="backtest-panel">
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('backtest.intro')}</p>
        {!canWrite && <p className="text-[12.5px] text-ink-500">{t('backtest.viewOnly')}</p>}

        <BacktestLimits />
        {canWrite && (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <div className="sm:col-span-3">
              <div className="flex items-center gap-1">
                <label className="mb-1 block text-[12px] text-ink-500" htmlFor="bt-source">
                {t('backtest.dataset')}
              </label>
                <HelpTip id="data.btDataset" />
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Select
                  id="bt-source"
                  className="min-w-[14rem] flex-1"
                  options={options}
                  value={dataSourceId}
                  onChange={setDataSourceId}
                />
                <input
                  ref={fileRef}
                  type="file"
                  accept=".csv,text/csv"
                  className="sr-only"
                  aria-label={t('backtest.upload')}
                  data-testid="backtest-file"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) upload.mutate(f);
                  }}
                />
                <Button
                  icon={upload.isPending ? Loader2 : Upload}
                  disabled={upload.isPending || !workspaceId}
                  onClick={() => fileRef.current?.click()}
                >
                  {upload.isPending ? t('backtest.uploading') : t('backtest.upload')}
                </Button>
              </div>
            </div>
            <div>
              <div className="flex items-center gap-1">
                <label className="mb-1 block text-[12px] text-ink-500" htmlFor="bt-target">
                {t('backtest.target')}
              </label>
                <HelpTip id="data.btTarget" />
              </div>
              <input
                id="bt-target"
                className={INPUT}
                value={outcome}
                placeholder={t('backtest.targetPlaceholder')}
                onChange={(e) => setOutcome(e.target.value)}
              />
            </div>
            <div>
              <div className="flex items-center gap-1">
                <label className="mb-1 block text-[12px] text-ink-500" htmlFor="bt-positive">
                {t('backtest.positive')}
              </label>
                <HelpTip id="data.btPositive" />
              </div>
              <input
                id="bt-positive"
                className={INPUT}
                value={positive}
                onChange={(e) => setPositive(e.target.value)}
              />
            </div>
            <div className="flex items-end">
              <Button
                variant="primary"
                icon={busy ? Loader2 : RefreshCw}
                disabled={!canStart}
                onClick={() => start.mutate()}
              >
                {busy ? t('backtest.running') : t('backtest.run')}
              </Button>
            </div>
          </div>
        )}

        {dataSourceId && canWrite && (
          <Preflight loading={preflight.isLoading} error={preflight.error} pre={pre} />
        )}

        {upload.error && (
          <p role="alert" className="error">
            {errorMessage(upload.error)}
          </p>
        )}
        {start.error && (
          <p role="alert" className="error">
            {errorMessage(start.error)}
          </p>
        )}

        {isActive(data) && data && (
          <p role="status" aria-live="polite" className="text-[12.5px] text-ink-500">
            {tx(`backtest.phase.${data.progress.phase}`, {
              defaultValue: t('backtest.phase.queued'),
            })}
          </p>
        )}
        {data?.status === 'failed' && (
          <p role="alert" className="error" data-testid="backtest-failed">
            {localizeCode(data.error?.code, data.error?.params, data.error?.message) ??
              t('backtest.failed')}
          </p>
        )}

        {result && v && (
          <div className="space-y-3" data-testid="backtest-result">
            <div className="flex flex-wrap items-center gap-2">
              <StatusChip tone={VERDICT_TONE[v.status]}>{t(`backtest.verdict.${v.status}`)}</StatusChip>
              <span className="text-[12.5px] text-ink-500">
                {t('backtest.rows', {
                  scored: formatInteger(result.data.rows_scored),
                  total: formatInteger(result.data.rows_total),
                })}
              </span>
            </div>
            <p className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="backtest-verdict-text">
              {tx(`backtest.verdictBody.${v.reason ?? v.status}`, {
                metric: v.metric ?? '',
                original: v.metric ? num(v.metric, v.original) : '-',
                new: v.metric ? num(v.metric, v.new) : '-',
                threshold: v.metric ? num(v.metric, v.threshold) : '-',
                pct: v.margin_pct,
                rows: formatInteger(v.rows),
                needed: formatInteger(v.needed ?? 0),
              })}
            </p>

            <table className="w-full text-[13px]" data-testid="backtest-metrics">
              <caption className="sr-only">{t('backtest.metricsTitle')}</caption>
              <thead>
                <tr className="text-left text-[11.5px] text-ink-500">
                  <th scope="col" className="py-1 font-medium">{t('backtest.col.metric')}</th>
                  <th scope="col" className="py-1 font-medium">{t('backtest.col.original')}</th>
                  <th scope="col" className="py-1 font-medium">{t('backtest.col.new')}</th>
                  <th scope="col" className="py-1 font-medium">{t('backtest.col.change')}</th>
                </tr>
              </thead>
              <tbody>
                {result.metrics.map((m) => (
                  <tr key={m.name} className={m.primary ? 'font-semibold' : ''}>
                    <th scope="row" className="py-1 text-left font-inherit">
                      {m.name}
                      {!m.higher_is_better && (
                        <span className="ml-1 text-[11px] font-normal text-ink-500">
                          ({t('backtest.lowerBetter')})
                        </span>
                      )}
                    </th>
                    <td className="py-1 font-mono tabular-nums">{num(m.name, m.original)}</td>
                    <td className="py-1 font-mono tabular-nums">{num(m.name, m.new)}</td>
                    <td className="py-1 font-mono tabular-nums">
                      {m.delta == null ? '-' : `${m.delta > 0 ? '+' : ''}${num(m.name, m.delta)}`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <Business result={result} />
            <Drift result={result} />

            {result.warnings.length > 0 && (
              <ul className="space-y-0.5 text-[12.5px] text-warn-700 dark:text-warn-500">
                {result.warnings.map((w, i) => (
                  <li key={`${w.code}-${i}`}>
                    {tx(`backtest.warn.${w.code}`, {
                      defaultValue: w.code,
                      ...warningParams(w.params),
                    })}
                  </li>
                ))}
              </ul>
            )}

            {canWrite && v.status === 'worse' && canRetrain(data) && (
              <Button variant="primary" onClick={() => setConfirming(true)}>
                {t('backtest.retrain.button')}
              </Button>
            )}
          </div>
        )}

        {data?.retrain && (
          <p role="status" className="text-[13px]">
            {t('backtest.retrain.started')}{' '}
            <Link className="underline" to={`/runs/${data.retrain.run_id}`}>
              {t('backtest.retrain.open')}
            </Link>
          </p>
        )}
      </div>

      <ConfirmDialog
        open={confirming}
        danger={false}
        title={t('backtest.retrain.title')}
        body={
          <div className="space-y-2 text-[13px]" data-testid="backtest-retrain-body">
            <fieldset className="space-y-1">
              <legend className="sr-only">{t('backtest.retrain.modeLabel')}</legend>
              {(['combined', 'new_only'] as const).map((m) => (
                <label key={m} className="flex items-center gap-2">
                  <input
                    type="radio"
                    name="bt-retrain-mode"
                    checked={mode === m}
                    onChange={() => setMode(m)}
                  />
                  {t(`backtest.retrain.mode.${m}`)}
                </label>
              ))}
            </fieldset>
            {retrain.data?.status === 'preview' ? (
              <>
                <p>
                  {t('backtest.retrain.body', {
                    name: retrain.data.pipeline_name,
                    rows: formatInteger(retrain.data.rows ?? 0),
                  })}
                </p>
                <p data-testid="backtest-retrain-counts" className="text-ink-600 dark:text-ink-300">
                  {retrain.data.mode === 'combined'
                    ? t('backtest.retrain.countsCombined', {
                        original: formatInteger(retrain.data.rows_original ?? 0),
                        added: formatInteger(
                          Math.max(0, retrain.data.rows_new - retrain.data.duplicates_removed),
                        ),
                        dupes: formatInteger(retrain.data.duplicates_removed),
                        total: formatInteger(retrain.data.rows_combined ?? 0),
                      })
                    : t('backtest.retrain.countsNew', { rows: formatInteger(retrain.data.rows_new) })}
                </p>
              </>
            ) : (
              <p>{retrain.isPending ? '…' : null}</p>
            )}
          </div>
        }
        confirmLabel={t('backtest.retrain.confirm')}
        pending={retrain.isPending || retrain.data?.status !== 'preview'}
        error={retrain.error ? errorMessage(retrain.error) : undefined}
        onConfirm={() => retrain.mutate({ confirm: true, mode })}
        onClose={() => {
          setConfirming(false);
          retrain.reset();
        }}
      />
      {confirming && (
        <PreviewLoader key={mode} run={() => retrain.mutate({ confirm: false, mode })} />
      )}
    </Card>
  );
}

/** Asks for the preview once when the dialog opens. */
function PreviewLoader({ run }: { run: () => void }) {
  useEffect(() => {
    run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

function Preflight({
  loading,
  error,
  pre,
}: {
  loading: boolean;
  error: unknown;
  pre: BacktestPreflight | undefined;
}) {
  const { t } = useTranslation('monitoring');
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  if (loading) {
    return (
      <p role="status" className="text-[12.5px] text-ink-500">
        {t('backtest.preflight.checking')}
      </p>
    );
  }
  if (error) {
    return (
      <p role="alert" className="error">
        {errorMessage(error)}
      </p>
    );
  }
  if (!pre) return null;
  return (
    <div className="space-y-0.5 text-[12.5px]" data-testid="backtest-preflight">
      <p className="text-ink-600 dark:text-ink-300">
        {t('backtest.preflight.rows', {
          rows: formatInteger(pre.rows),
          labelled: formatInteger(pre.rows_labelled),
        })}
      </p>
      {pre.errors.map((e, i) => (
        <p key={`${e.code}-${i}`} role="alert" className="error">
          {localizeCode(e.code, e.params, e.code)}
        </p>
      ))}
      {pre.warnings.map((w, i) => (
        <p key={`${w.code}-${i}`} className="text-warn-700 dark:text-warn-500">
          {tx(`backtest.warn.${w.code}`, { defaultValue: w.code, ...warningParams(w.params) })}
        </p>
      ))}
      {pre.ok && pre.warnings.length === 0 && (
        <p className="text-success-700 dark:text-success-500">{t('backtest.preflight.ok')}</p>
      )}
    </div>
  );
}

function Business({ result }: { result: NonNullable<Backtest['result']> }) {
  const { t } = useTranslation('monitoring');
  const b = result.business;
  if (!b) return null;
  if (!b.available) {
    return (
      <section className="text-[12.5px] text-ink-500" data-testid="backtest-business">
        <h4 className="font-semibold text-ink-700 dark:text-ink-200">{t('backtest.business.title')}</h4>
        <p>{t('backtest.business.none')}</p>
      </section>
    );
  }
  const money = b.money;
  const fmt = (n: number | null | undefined) =>
    n == null
      ? '-'
      : new Intl.NumberFormat(undefined, {
          style: money?.currency ? 'currency' : 'decimal',
          currency: money?.currency ?? undefined,
          maximumFractionDigits: 0,
        }).format(n);
  return (
    <section className="space-y-0.5 text-[13px]" data-testid="backtest-business">
      <h4 className="text-[13px] font-semibold text-ink-700 dark:text-ink-200">
        {t('backtest.business.title')}
      </h4>
      <p className="text-[12px] text-ink-500">
        {t(b.source === 'deployment_rule' ? 'backtest.business.ruleDeployment' : 'backtest.business.ruleSaved', {
          threshold: formatDecimal(b.threshold ?? 0, 3),
        })}
      </p>
      <p>{t('backtest.business.acted', { count: b.acted ?? 0, rows: b.rows ?? 0 })}</p>
      <p>
        {t('backtest.business.right', { count: b.right ?? 0, share: formatPercent(b.right_share, 0) })},{' '}
        {t('backtest.business.wrong', { count: b.wrong ?? 0 })}
      </p>
      <p>
        {t('backtest.business.caught', {
          caught: b.caught ?? 0,
          real: b.real_positives ?? 0,
          share: formatPercent(b.caught_share, 0),
        })}
      </p>
      {b.original && (
        <p className="text-[12px] text-ink-500">
          {t('backtest.business.before', {
            right: formatPercent(b.original.right_share, 0),
            caught: formatPercent(b.original.caught_share, 0),
          })}
        </p>
      )}
      {money && money.net != null && (
        <>
          <p>{t('backtest.business.net', { value: fmt(money.net) })}</p>
          <p className="text-[12px] text-ink-500">
            {t('backtest.business.nothing', { value: fmt(money.nothing) })}
          </p>
        </>
      )}
    </section>
  );
}

function Drift({ result }: { result: NonNullable<Backtest['result']> }) {
  const { t } = useTranslation('monitoring');
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const d = result.drift;
  if (!d) return null;
  const names = (d.features ?? [])
    .filter((f) => f.score >= 0.1)
    .slice(0, 3)
    .map((f) => f.name)
    .join(', ');
  return (
    <section className="space-y-0.5 text-[13px]" data-testid="backtest-drift">
      <h4 className="font-semibold text-ink-700 dark:text-ink-200">{t('backtest.drift.title')}</h4>
      <p>
        {tx(`backtest.drift.${d.status}`, {
          defaultValue: t('backtest.drift.unavailable'),
          rows: formatInteger(d.rows ?? 0),
          needed: formatInteger(d.needed ?? 0),
        })}
      </p>
      {names && <p className="text-[12px] text-ink-500">{t('backtest.drift.top', { names })}</p>}
    </section>
  );
}
