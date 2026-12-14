/**
 * Responsible AI of one trained model (Model > Responsible AI): the data it
 * was checked on, why it answers as it does (one row and overall), how an input
 * moves the answer, where it fails most, what would have to change to get
 * another answer, and a scorecard to download.
 *
 * Contract: services/api/pycaret_server/api/rai.py
 */
import { useMutation, useQuery } from '@tanstack/react-query';
import { Download, Gauge, Lightbulb, LineChart, Search, ShieldCheck } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { saveBlob } from '@/api/downloads';
import { errorMessage } from '@/api/errors';
import { raiApi, type RaiOverview } from '@/api/rai';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { show } from '@/components/whatif/whatifLogic';
import { formatNumber, formatPercent } from '@/i18n/format';
import { ContributionBars } from './ContributionBars';
import { CounterfactualSearch } from './CounterfactualSearch';
import { ErrorHeatmap } from './ErrorHeatmap';
import { PdpChart } from './PdpChart';
import { cohortText, sortCohorts } from './rai.helpers';

export interface ResponsibleAIPanelProps {
  runId: string;
  trialId: string;
  /** Open another tab of the model page (fairness, treatment effect). */
  onOpenTab?: (tab: 'fairness' | 'uplift') => void;
}

const NONE = '__none__';

function Err({ error }: { error: unknown }) {
  return (
    <p role="alert" className="text-[13px] text-danger-600 dark:text-danger-400">
      {errorMessage(error)}
    </p>
  );
}

const lbl = 'mb-1 block text-[12px] text-ink-600 dark:text-ink-300';

export function ResponsibleAIPanel({ runId, trialId, onOpenTab }: ResponsibleAIPanelProps) {
  const { t } = useTranslation('rai');
  const overview = useQuery({
    queryKey: ['rai', runId, trialId, 'overview'],
    queryFn: () => raiApi.overview(runId, trialId),
    staleTime: 5 * 60_000,
    retry: false,
  });
  if (overview.isPending) {
    return (
      <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
        {t('loading')}
      </p>
    );
  }
  if (overview.isError) {
    return (
      <Card>
        <Err error={overview.error} />
      </Card>
    );
  }
  return <Sections runId={runId} trialId={trialId} ov={overview.data} onOpenTab={onOpenTab} />;
}

function Sections({ runId, trialId, ov, onOpenTab }: { runId: string; trialId: string; ov: RaiOverview; onOpenTab?: ResponsibleAIPanelProps['onOpenTab'] }) {
  const { t } = useTranslation('rai');
  const [sample, setSample] = useState('0');
  const hasSamples = ov.samples.length > 0;
  const sampleOptions = ov.samples.map((s, i) => ({ value: String(i), label: t('sampleOption', { n: i + 1, actual: show(s.actual) }) }));
  const row = hasSamples ? (ov.samples[Number(sample)]?.values ?? null) : null;
  return (
    <div className="space-y-4" data-testid="rai-panel">
      <div>
        <h3 className="text-[15px] font-semibold text-ink-900 dark:text-ink-50">{t('title')}</h3>
        <p className="mt-0.5 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('lead')}</p>
      </div>

      <OverviewCard ov={ov} />

      {hasSamples && (
        <Card header={t('sample.title')}>
          <label htmlFor="rai-sample" className={lbl}>
            {t('sample.pick')}
          </label>
          <Select id="rai-sample" className="max-w-md" value={sample} options={sampleOptions} onChange={setSample} />
          <p className="mt-1 text-[11.5px] text-ink-500 dark:text-ink-400">{t('sample.hint')}</p>
        </Card>
      )}

      <ExplainCard runId={runId} trialId={trialId} ov={ov} index={hasSamples ? Number(sample) : null} />
      <ImportanceCard runId={runId} trialId={trialId} ov={ov} />
      <PdpCard runId={runId} trialId={trialId} ov={ov} />
      <ErrorsCard runId={runId} trialId={trialId} ov={ov} />

      <Card
        header={
          <span className="flex items-center gap-1">
            {t('cf.title')}
            <HelpTip id="runs.raiCounterfactual" />
          </span>
        }
      >
        <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('cf.lead')}</p>
        <CounterfactualSearch
          task={ov.task}
          classes={ov.classes}
          features={ov.features.map((f) => ({ name: f.name, changeable: f.changeable, blocked: f.blocked }))}
          row={row}
          search={(body) => raiApi.counterfactuals(runId, trialId, { row: row ?? {}, ...body })}
        />
      </Card>

      {ov.uplift.available && (
        <Card header={t('uplift.title')}>
          <p className="max-w-prose text-[13px] text-ink-700 dark:text-ink-200" data-testid="uplift-note">
            {t('uplift.note', { columns: ov.uplift.columns.join(', ') })}
          </p>
          {onOpenTab && (
            <Button className="mt-2" onClick={() => onOpenTab('uplift')}>
              {t('uplift.open')}
            </Button>
          )}
        </Card>
      )}

      <FairnessCard ov={ov} onOpenTab={onOpenTab} />
      <MonitoringCard ov={ov} />
      <ScorecardCard runId={runId} trialId={trialId} />
    </div>
  );
}

function OverviewCard({ ov }: { ov: RaiOverview }) {
  const { t } = useTranslation('rai');
  const b = ov.data_balance;
  return (
    <Card
      header={
        <span className="flex items-center gap-1">
          {t('overview.title')}
          <HelpTip id="runs.raiBalance" />
        </span>
      }
    >
      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Stat k={t('overview.target')} v={ov.target} />
        <Stat k={t('overview.task')} v={t(`task.${ov.task}`)} />
        <Stat k={t('overview.holdout')} v={formatNumber(ov.holdout_rows)} />
      </dl>
      <div className="mt-3" data-testid="data-balance">
        <h4 className="text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{t('balance.title')}</h4>
        {b.target.kind === 'classes' ? (
          <ul className="mt-1.5 space-y-1" aria-label={t('balance.classesAria')}>
            {b.target.classes.map((c) => (
              <li key={c.value} className="flex items-center gap-2 text-[12.5px]">
                <span className="w-28 shrink-0 truncate text-ink-700 dark:text-ink-200">{c.value}</span>
                <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                  <span className="block h-full rounded-full bg-accent-600" style={{ width: `${Math.max(1, Math.round(c.share * 100))}%` }} />
                </span>
                <span className="w-24 shrink-0 text-right font-mono tabular-nums">
                  {formatPercent(c.share, 1)} · {formatNumber(c.n)}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-[12.5px] text-ink-700 dark:text-ink-200">
            {t('balance.numberSummary', {
              low: formatNumber(b.target.p05, { maximumSignificantDigits: 4 }),
              median: formatNumber(b.target.median, { maximumSignificantDigits: 4 }),
              high: formatNumber(b.target.p95, { maximumSignificantDigits: 4 }),
            })}
          </p>
        )}
        {b.target.kind === 'classes' && b.target.imbalance_ratio !== null && b.target.imbalance_ratio >= 3 && (
          <p className="mt-1 text-[12px] text-warn-700 dark:text-warn-400">{t('balance.imbalance', { ratio: formatNumber(b.target.imbalance_ratio, { maximumFractionDigits: 1 }) })}</p>
        )}
        {b.flags.length === 0 ? (
          <p className="mt-2 text-[12.5px] text-ink-600 dark:text-ink-300">{t('balance.noFlags')}</p>
        ) : (
          <div className="mt-2" data-testid="balance-flags">
            <p className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">{t('balance.flagged', { count: b.flags.length })}</p>
            <ul className="mt-1 space-y-1.5">
              {b.columns
                .filter((c) => c.flag)
                .map((c) => (
                  <li key={c.column} className="rounded-lg border border-warn-500/40 px-3 py-1.5 text-[12.5px]">
                    <span className="font-medium text-ink-900 dark:text-ink-50">{c.column}</span>
                    <span className="ml-2 text-ink-600 dark:text-ink-300">
                      {c.smallest_share !== null && t('balance.smallest', { share: formatPercent(c.smallest_share, 1) })}
                      {c.rate_gap !== null && ` · ${t(b.rate_kind === 'positive_rate' ? 'balance.rateGap' : 'balance.meanGap', { gap: formatPercent(c.rate_gap, 1) })}`}
                    </span>
                  </li>
                ))}
            </ul>
          </div>
        )}
      </div>
    </Card>
  );
}

function Stat({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-xl border border-[#ececef] px-3 py-2 dark:border-ink-800">
      <dt className="text-[11.5px] font-medium text-ink-500">{k}</dt>
      <dd className="mt-0.5 truncate font-mono text-[15px] text-ink-900 dark:text-ink-50" title={v}>
        {v}
      </dd>
    </div>
  );
}

function ClassPicker({ ov, value, onChange, id }: { ov: RaiOverview; value: string; onChange: (v: string) => void; id: string }) {
  const { t } = useTranslation('rai');
  if (ov.task !== 'classification' || !ov.classes) return null;
  return (
    <div className="min-w-[8rem]">
      <label htmlFor={id} className={lbl}>
        {t('forClass')}
      </label>
      <Select id={id} value={value} options={ov.classes.map((c) => ({ value: c, label: c }))} onChange={onChange} />
    </div>
  );
}

function ExplainCard({ runId, trialId, ov, index }: { runId: string; trialId: string; ov: RaiOverview; index: number | null }) {
  const { t } = useTranslation('rai');
  const id = useId();
  const [cls, setCls] = useState(ov.classes?.[ov.classes.length - 1] ?? '');
  const explain = useMutation({
    mutationFn: () =>
      raiApi.explain(runId, trialId, { sample_indexes: [index ?? 0], ...(ov.task === 'classification' && cls ? { class: cls } : {}) }),
  });
  return (
    <Card
      header={
        <span className="flex items-center gap-1">
          <Lightbulb className="h-4 w-4 text-ink-500" aria-hidden />
          {t('explain.title')}
          <HelpTip id="runs.raiExplain" />
        </span>
      }
    >
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('explain.lead')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <ClassPicker ov={ov} value={cls} onChange={(v) => { explain.reset(); setCls(v); }} id={`${id}-c`} />
        <Button variant="primary" icon={Search} disabled={index === null || explain.isPending} onClick={() => explain.mutate()}>
          {explain.isPending ? t('explain.working') : t('explain.run')}
        </Button>
      </div>
      <div aria-live="polite" className="mt-3">
        {explain.isError && <Err error={explain.error} />}
        {explain.data?.explanations[0] && <ContributionBars item={explain.data.explanations[0]} probability={ov.task === 'classification'} />}
      </div>
    </Card>
  );
}

function ImportanceCard({ runId, trialId, ov }: { runId: string; trialId: string; ov: RaiOverview }) {
  const { t } = useTranslation('rai');
  const id = useId();
  const [cls, setCls] = useState(ov.classes?.[ov.classes.length - 1] ?? '');
  const imp = useMutation({
    mutationFn: () => raiApi.importance(runId, trialId, ov.task === 'classification' && cls ? cls : undefined),
  });
  const rows = imp.data?.features.slice(0, 15) ?? [];
  const max = Math.max(...rows.map((r) => r.mean_abs), 1e-12);
  return (
    <Card
      header={
        <span className="flex items-center gap-1">
          <Gauge className="h-4 w-4 text-ink-500" aria-hidden />
          {t('importance.title')}
          <HelpTip id="runs.raiImportance" />
        </span>
      }
    >
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('importance.lead')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <ClassPicker ov={ov} value={cls} onChange={(v) => { imp.reset(); setCls(v); }} id={`${id}-c`} />
        <Button variant="primary" disabled={imp.isPending} onClick={() => imp.mutate()}>
          {imp.isPending ? t('importance.working') : t('importance.run')}
        </Button>
      </div>
      <div aria-live="polite" className="mt-3">
        {imp.isError && <Err error={imp.error} />}
        {imp.data && (
          <ul className="space-y-1.5" aria-label={t('importance.listAria')} data-testid="importance-bars">
            {rows.map((r) => (
              <li key={r.feature} className="text-[12.5px]">
                <div className="flex justify-between gap-2">
                  <span className="min-w-0 truncate text-ink-800 dark:text-ink-100">{r.feature}</span>
                  <span className="shrink-0 font-mono tabular-nums text-ink-600 dark:text-ink-300">{formatPercent(r.share, 1)}</span>
                </div>
                <span className="mt-0.5 block h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800">
                  <span className="block h-full rounded-full bg-accent-600" style={{ width: `${Math.max(2, Math.round((r.mean_abs / max) * 100))}%` }} />
                </span>
              </li>
            ))}
          </ul>
        )}
        {imp.data && <p className="mt-2 text-[11.5px] text-ink-500 dark:text-ink-400">{t('importance.footnote', { rows: imp.data.rows })}</p>}
      </div>
    </Card>
  );
}

function PdpCard({ runId, trialId, ov }: { runId: string; trialId: string; ov: RaiOverview }) {
  const { t } = useTranslation('rai');
  const id = useId();
  const usable = ov.features.filter((f) => f.kind !== 'other');
  const [feature, setFeature] = useState(usable[0]?.name ?? '');
  const [centered, setCentered] = useState(false);
  const [cls, setCls] = useState(ov.classes?.[ov.classes.length - 1] ?? '');
  const pdp = useMutation({
    mutationFn: () =>
      raiApi.pdp(runId, trialId, { feature, centered, ice_rows: 30, ...(ov.task === 'classification' && cls ? { class: cls } : {}) }),
  });
  return (
    <Card
      header={
        <span className="flex items-center gap-1">
          <LineChart className="h-4 w-4 text-ink-500" aria-hidden />
          {t('pdp.title')}
          <HelpTip id="runs.raiPdp" />
        </span>
      }
    >
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('pdp.lead')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[10rem] flex-1">
          <label htmlFor={`${id}-f`} className={lbl}>
            {t('pdp.feature')}
          </label>
          <Select id={`${id}-f`} value={feature} options={usable.map((f) => ({ value: f.name, label: f.name }))} onChange={(v) => { pdp.reset(); setFeature(v); }} />
        </div>
        <ClassPicker ov={ov} value={cls} onChange={(v) => { pdp.reset(); setCls(v); }} id={`${id}-c`} />
        <label className="flex items-center gap-2 pb-1.5 text-[13px] text-ink-800 dark:text-ink-100">
          <Checkbox checked={centered} onChange={(v) => { pdp.reset(); setCentered(v); }} aria-label={t('pdp.centered')} />
          {t('pdp.centered')}
        </label>
        <Button variant="primary" disabled={!feature || pdp.isPending} onClick={() => pdp.mutate()}>
          {pdp.isPending ? t('pdp.working') : t('pdp.run')}
        </Button>
      </div>
      <div aria-live="polite" className="mt-3">
        {pdp.isError && <Err error={pdp.error} />}
        {pdp.data && <PdpChart data={pdp.data} probability={ov.task === 'classification'} />}
      </div>
    </Card>
  );
}

function ErrorsCard({ runId, trialId, ov }: { runId: string; trialId: string; ov: RaiOverview }) {
  const { t } = useTranslation('rai');
  const tt = t as unknown as (k: string, o?: Record<string, unknown>) => string;
  const id = useId();
  const inputs = ov.features.filter((f) => f.kind !== 'other' && f.blocked !== 'id');
  const [hx, setHx] = useState(NONE);
  const [hy, setHy] = useState(NONE);
  const analysis = useMutation({
    mutationFn: () =>
      raiApi.errorAnalysis(runId, trialId, {
        max_depth: 3,
        ...(hx !== NONE ? { heat_x: hx, ...(hy !== NONE && hy !== hx ? { heat_y: hy } : {}) } : {}),
      }),
  });
  const opts = (none: string) => [{ value: NONE, label: none }, ...inputs.map((f) => ({ value: f.name, label: f.name }))];
  const a = analysis.data;
  return (
    <Card
      header={
        <span className="flex items-center gap-1">
          <ShieldCheck className="h-4 w-4 text-ink-500" aria-hidden />
          {t('errors.title')}
          <HelpTip id="runs.raiErrors" />
        </span>
      }
    >
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('errors.lead')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[9rem]">
          <label htmlFor={`${id}-x`} className={lbl}>
            {t('errors.heatX')}
          </label>
          <Select id={`${id}-x`} value={hx} options={opts(t('errors.noHeat'))} onChange={(v) => { analysis.reset(); setHx(v); }} />
        </div>
        <div className="min-w-[9rem]">
          <label htmlFor={`${id}-y`} className={lbl}>
            {t('errors.heatY')}
          </label>
          <Select id={`${id}-y`} value={hy} disabled={hx === NONE} options={opts(t('errors.noSecond'))} onChange={(v) => { analysis.reset(); setHy(v); }} />
        </div>
        <Button variant="primary" disabled={analysis.isPending} onClick={() => analysis.mutate()}>
          {analysis.isPending ? t('errors.working') : t('errors.run')}
        </Button>
      </div>
      <div aria-live="polite" className="mt-3 space-y-3">
        {analysis.isError && <Err error={analysis.error} />}
        {a && (
          <>
            <p className="text-[13px] text-ink-800 dark:text-ink-100" data-testid="error-overall">
              {t('errors.overall', { rate: formatPercent(a.error_rate, 1), errors: formatNumber(a.errors), rows: formatNumber(a.rows) })}{' '}
              <span className="text-[12px] text-ink-500 dark:text-ink-400">
                {a.error_definition.kind === 'misclassified'
                  ? t('errors.defClass')
                  : t('errors.defRegression', { threshold: formatNumber(a.error_definition.threshold, { maximumSignificantDigits: 4 }) })}
              </span>
            </p>
            {a.cohorts.length === 0 ? (
              <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('errors.noCohorts')}</p>
            ) : (
              <ol className="space-y-2" data-testid="error-cohorts" aria-label={t('errors.cohortsAria')}>
                {sortCohorts(a.cohorts).map((c) => (
                  <li key={c.node} className="rounded-lg border border-[#ececef] px-3 py-2 text-[12.5px] dark:border-ink-800" data-testid="error-cohort">
                    <p className="text-ink-900 dark:text-ink-50">{cohortText(c, tt)}</p>
                    <p className="mt-0.5 text-ink-600 dark:text-ink-300">
                      {t('errors.cohortStats', {
                        rate: formatPercent(c.error_rate, 1),
                        n: formatNumber(c.n),
                        share: formatPercent(c.share, 0),
                        lift: formatNumber(c.lift, { maximumFractionDigits: 1 }),
                      })}
                    </p>
                  </li>
                ))}
              </ol>
            )}
            {a.heatmap && <ErrorHeatmap heat={a.heatmap} />}
          </>
        )}
      </div>
    </Card>
  );
}

function FairnessCard({ ov, onOpenTab }: { ov: RaiOverview; onOpenTab?: ResponsibleAIPanelProps['onOpenTab'] }) {
  const { t } = useTranslation('rai');
  const f = ov.fairness;
  const tone = f.status === 'ok' ? 'pill-success' : f.status === 'flag' ? 'pill-danger' : f.status === 'review' ? 'pill-warn' : 'pill-neutral';
  const known = ['ok', 'review', 'flag', 'insufficient', 'not_assessed'].includes(f.status);
  return (
    <Card header={t('fairness.title')}>
      <p className="flex flex-wrap items-center gap-2 text-[13px] text-ink-800 dark:text-ink-100" data-testid="fairness-summary">
        <span className={tone}>{known ? t(`fairness.status.${f.status as 'ok'}`) : f.status}</span>
        {f.status === 'not_assessed' && <span className="text-ink-600 dark:text-ink-300">{t('fairness.notAssessed')}</span>}
      </p>
      {(f.attributes ?? []).length > 0 && (
        <ul className="mt-2 space-y-1 text-[12.5px] text-ink-700 dark:text-ink-200">
          {(f.attributes ?? []).map((a) => (
            <li key={a.column}>
              <span className="font-medium">{a.column}</span> · {a.overall}
            </li>
          ))}
        </ul>
      )}
      {onOpenTab && (
        <Button className="mt-2" onClick={() => onOpenTab('fairness')}>
          {t('fairness.open')}
        </Button>
      )}
    </Card>
  );
}

function MonitoringCard({ ov }: { ov: RaiOverview }) {
  const { t } = useTranslation('rai');
  if (!ov.monitoring || ov.monitoring.length === 0) return null;
  return (
    <Card header={t('monitoring.title')}>
      <ul className="space-y-1.5 text-[12.5px] text-ink-700 dark:text-ink-200" data-testid="monitoring-snapshot">
        {ov.monitoring.map((m) => (
          <li key={m.deployment_id}>
            <span className="font-medium">{m.endpoint_slug}</span>
            {' · '}
            {m.window ? t('monitoring.latest', { date: m.window.window_start.slice(0, 10) }) : t('monitoring.none')}
            {(m.open_alerts ?? 0) > 0 && <span className="ml-2 pill-danger">{t('monitoring.alerts', { count: m.open_alerts })}</span>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function ScorecardCard({ runId, trialId }: { runId: string; trialId: string }) {
  const { t, i18n } = useTranslation('rai');
  const id = useId();
  const [lang, setLang] = useState<'en' | 'es'>(i18n.language?.startsWith('es') ? 'es' : 'en');
  const download = useMutation({
    mutationFn: async () => {
      const { blob } = await raiApi.scorecardPdf(runId, trialId, lang);
      saveBlob(blob, `scorecard_${trialId.slice(0, 8)}_${lang}.pdf`);
    },
  });
  return (
    <Card header={t('scorecard.title')}>
      <p className="mb-3 max-w-prose text-[13px] text-ink-600 dark:text-ink-300">{t('scorecard.lead')}</p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-[8rem]">
          <label htmlFor={id} className={lbl}>
            {t('scorecard.language')}
          </label>
          <Select
            id={id}
            value={lang}
            options={[
              { value: 'en', label: t('scorecard.en') },
              { value: 'es', label: t('scorecard.es') },
            ]}
            onChange={(v) => setLang(v as 'en' | 'es')}
          />
        </div>
        <Button variant="primary" icon={Download} disabled={download.isPending} onClick={() => download.mutate()}>
          {download.isPending ? t('scorecard.preparing') : t('scorecard.download')}
        </Button>
      </div>
      {download.isError && (
        <div className="mt-2">
          <Err error={download.error} />
        </div>
      )}
    </Card>
  );
}
