/**
 * "Who does the discount help": uplift from an experiment (treated and control rows).
 * The server refuses, with a coded and friendly error, when the data is not an experiment.
 * Nothing is stored or applied: it estimates, shows how well the ranking holds up on
 * unseen rows, and lists the people to act on first.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Download, Megaphone, TriangleAlert } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatInteger, formatNumber, formatPercent } from '@/i18n/format';
import { UpliftChart } from './UpliftChart';
import { csv } from './upliftCsv';
import type { UpliftMethod, UpliftModel, UpliftResult } from './upliftTypes';

const SHOWN_ROWS = 20;

/** `preferTreatment`: the column a link already named as "who got the offer". */
export function UpliftPanel({ runId, preferTreatment }: { runId: string; preferTreatment?: string }) {
  const { t } = useTranslation('runs');
  const opts = useQuery({ queryKey: ['runs', runId, 'uplift'], queryFn: () => runsApi.upliftOptions(runId), retry: false });
  const [treatment, setTreatment] = useState('');
  const [treated, setTreated] = useState('');
  const [positive, setPositive] = useState('');
  const [method, setMethod] = useState<UpliftMethod>('t_learner');
  const [model, setModel] = useState<UpliftModel>('gradient_boosting');
  const [top, setTop] = useState('10');
  const [value, setValue] = useState('');
  const [cost, setCost] = useState('');
  const [redeem, setRedeem] = useState('');
  const loaded = opts.data;
  const cand = loaded?.candidates.find((c) => c.column === treatment);

  useEffect(() => {
    if (loaded && !treatment && loaded.candidates[0]) {
      const preferred = loaded.candidates.find((c) => c.column === preferTreatment);
      setTreatment((preferred ?? loaded.candidates[0]).column);
    }
  }, [loaded, treatment, preferTreatment]);
  useEffect(() => {
    if (cand) setTreated(cand.suggested_treated ?? cand.values[0] ?? '');
  }, [cand]);

  const run = useMutation({
    mutationFn: () => {
      const v = Number.parseFloat(value);
      const c = Number.parseFloat(cost);
      const r = Number.parseFloat(redeem);
      return runsApi.runUplift(runId, {
        treatment,
        treated_value: treated || undefined,
        positive_class:
          loaded?.task === 'classification' ? positive || loaded.default_positive_class || undefined : undefined,
        method,
        model,
        top_percent: Math.min(50, Math.max(1, Number.parseFloat(top) || 10)),
        value_per_outcome: Number.isFinite(v) ? v : undefined,
        cost_per_contact: Number.isFinite(c) ? c : undefined,
        cost_per_redemption: Number.isFinite(r) ? r : undefined,
      });
    },
  });

  if (opts.isPending) return <p className="text-sm text-ink-500 dark:text-ink-400">{t('uplift.loading')}</p>;
  if (opts.error) {
    return (
      <p role="alert" className="text-sm text-red-600 dark:text-red-400">
        {errorMessage(opts.error)}
      </p>
    );
  }
  const data = opts.data;
  const res = run.data;

  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('uplift.lead')}</p>

      <Card
        header={
          <>
            <Megaphone className="h-4 w-4 text-ink-500" aria-hidden />
            {t('uplift.setup')}
          </>
        }
      >
        {data.candidates.length === 0 ? (
          <p role="status" className="text-sm text-ink-600 dark:text-ink-300">
            {t('uplift.noCandidates', { target: data.target })}
          </p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <HelpLabel help="runs.upliftTreatment" label={<span className="flex items-center gap-1">
                {t('uplift.treatment')} 
              </span>} className="block text-sm">
<select className="input mt-1 w-full py-1 text-sm" value={treatment} onChange={(e) => setTreatment(e.target.value)}>
                {data.candidates.map((c) => (
                  <option key={c.column} value={c.column}>
                    {c.column}
                  </option>
                ))}
              </select>
</HelpLabel>
            <HelpLabel help="runs.upliftTreatment" label=<span className="flex items-center gap-1">{t('uplift.treatedValue')}</span> className="block text-sm">
              <select className="input mt-1 w-full py-1 text-sm" value={treated} onChange={(e) => setTreated(e.target.value)}>
                {cand?.values.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </HelpLabel>
            {data.task === 'classification' && (data.classes?.length ?? 0) > 0 && (
              <HelpLabel help="data.upOutcome" label=<span className="flex items-center gap-1">
                  {t('uplift.outcome', { target: data.target })}
                </span> className="block text-sm">
                <select
                  className="input mt-1 w-full py-1 text-sm"
                  value={positive || data.default_positive_class || ''}
                  onChange={(e) => setPositive(e.target.value)}
                >
                  {data.classes?.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </HelpLabel>
            )}
            <HelpLabel help="runs.upliftMethod" label={<span className="flex items-center gap-1">
                {t('uplift.method')} 
              </span>} className="block text-sm">
<select className="input mt-1 w-full py-1 text-sm" value={method} onChange={(e) => setMethod(e.target.value as UpliftMethod)}>
                <option value="t_learner">{t('uplift.methods.t_learner')}</option>
                <option value="s_learner">{t('uplift.methods.s_learner')}</option>
              </select>
</HelpLabel>
            <HelpLabel help="runs.upliftMethod" label=<span className="flex items-center gap-1">{t('uplift.model')}</span> className="block text-sm">
              <select className="input mt-1 w-full py-1 text-sm" value={model} onChange={(e) => setModel(e.target.value as UpliftModel)}>
                <option value="gradient_boosting">{t('uplift.models.gradient_boosting')}</option>
                <option value="random_forest">{t('uplift.models.random_forest')}</option>
                <option value="linear">{t('uplift.models.linear')}</option>
              </select>
            </HelpLabel>
            <HelpLabel help="data.upTop" label=<span className="flex items-center gap-1">{t('uplift.top')}</span> className="block text-sm">
              <input className="input mt-1 w-full py-1 text-sm" inputMode="decimal" value={top} onChange={(e) => setTop(e.target.value)} />
            </HelpLabel>
            <HelpLabel help="data.upValue" label=<span className="flex items-center gap-1">{t('uplift.value')}</span> className="block text-sm">
              <input className="input mt-1 w-full py-1 text-sm" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
            </HelpLabel>
            <HelpLabel help="data.upCost" label=<span className="flex items-center gap-1">{t('uplift.cost')}</span> className="block text-sm">
              <input className="input mt-1 w-full py-1 text-sm" inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} />
            </HelpLabel>
            {loaded?.task === 'classification' && (
              <HelpLabel help="data.upRedeem" label=<span className="flex items-center gap-1">{t('uplift.redeem')}</span> className="block text-sm">
                <input className="input mt-1 w-full py-1 text-sm" inputMode="decimal" value={redeem} onChange={(e) => setRedeem(e.target.value)} />
              </HelpLabel>
            )}
          </div>
        )}
        {data.candidates.length > 0 && (
          <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
            <Button variant="primary" disabled={!treatment || run.isPending} onClick={() => run.mutate()}>
              {run.isPending ? t('uplift.running') : res ? t('uplift.rerun') : t('uplift.run')}
            </Button>
            {run.error && (
              <span role="alert" className="min-w-0 text-sm text-red-600 dark:text-red-400">
                {errorMessage(run.error)}
              </span>
            )}
          </div>
        )}
      </Card>

      {!res && !run.isPending && data.candidates.length > 0 && (
        <p role="status" className="text-[13px] text-ink-500 dark:text-ink-400">
          {t('uplift.none')}
        </p>
      )}

      {res && <Results res={res} />}
    </div>
  );
}

function Results({ res }: { res: UpliftResult }) {
  const { t } = useTranslation('runs');
  const binary = res.outcome.kind === 'binary';
  const eff = (v: number | null) =>
    v === null ? '-' : binary ? `${v > 0 ? '+' : ''}${formatNumber(v * 100, { maximumFractionDigits: 1 })} ${t('uplift.pts')}` : `${v > 0 ? '+' : ''}${formatNumber(v, { maximumFractionDigits: 2 })}`;
  const lvl = (v: number | null) => (v === null ? '-' : binary ? formatPercent(v) : formatNumber(v, { maximumFractionDigits: 2 }));
  const a = res.average_effect;
  const tg = res.targeting;
  const download = () => {
    const url = URL.createObjectURL(new Blob([csv(res)], { type: 'text/csv;charset=utf-8' }));
    const el = document.createElement('a');
    el.href = url;
    el.download = 'uplift-targets.csv';
    el.click();
    URL.revokeObjectURL(url);
  };
  return (
    <>
      <div
        role="status"
        className={`rounded-lg border px-3 py-2 text-sm ${
          res.verdict === 'clear'
            ? 'border-green-300 bg-green-50 text-green-900 dark:border-green-800 dark:bg-green-950 dark:text-green-100'
            : 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100'
        }`}
      >
        <strong className="font-semibold">{t(`uplift.verdict.${res.verdict}.title`)}</strong>{' '}
        {t(`uplift.verdict.${res.verdict}.body`, {
          top: formatNumber(tg.top_percent, { maximumFractionDigits: 0 }),
          top_effect: eff(tg.observed_uplift),
          avg_effect: eff(a.effect),
        })}
      </div>

      <Card header={t('uplift.average')}>
        <dl className="grid gap-3 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('uplift.treated', { n: formatInteger(res.treatment.n_treated) })}</dt>
            <dd className="text-lg font-semibold">{lvl(a.treated)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('uplift.control', { n: formatInteger(res.treatment.n_control) })}</dt>
            <dd className="text-lg font-semibold">{lvl(a.control)}</dd>
          </div>
          <div>
            <dt className="flex items-center gap-1 text-xs text-ink-500 dark:text-ink-400">
              {t('uplift.effect')} <HelpTip id="runs.upliftEffect" />
            </dt>
            <dd className="text-lg font-semibold">{eff(a.effect)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('uplift.interval')}</dt>
            <dd className="text-sm">
              {eff(a.ci_low)} .. {eff(a.ci_high)}
            </dd>
          </div>
        </dl>
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">
          {t('uplift.rowsUsed', { rows: formatInteger(res.rows_used), folds: res.folds })}
        </p>
      </Card>

      {res.warnings.length > 0 && (
        <ul className="space-y-1" aria-label={t('uplift.warnings')}>
          {res.warnings.map((w, i) => (
            <li key={i} className="flex items-start gap-2 text-[13px] text-amber-800 dark:text-amber-200">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
              <span>
                {t(`uplift.warn.${w.kind}`, {
                  ...w.params,
                  defaultValue: w.kind,
                })}
              </span>
            </li>
          ))}
        </ul>
      )}

      <Card
        header={
          <>
            {t('uplift.qini')} <HelpTip id="runs.upliftQini" />
          </>
        }
      >
        <UpliftChart curves={res.curves} coefficient={res.qini_coefficient} />
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">{t('uplift.qiniHint')}</p>
      </Card>

      <Card
        header={
          <>
            {t('uplift.deciles')} <HelpTip id="runs.upliftDecile" />
          </>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[28rem] text-left text-sm">
            <thead className="text-xs text-ink-500 dark:text-ink-400">
              <tr>
                <th className="py-1 pr-3 font-medium">{t('uplift.tbl.group')}</th>
                <th className="py-1 pr-3 font-medium">{t('uplift.tbl.people')}</th>
                <th className="py-1 pr-3 font-medium">{t('uplift.tbl.predicted')}</th>
                <th className="py-1 font-medium">{t('uplift.tbl.observed')}</th>
              </tr>
            </thead>
            <tbody>
              {res.deciles.map((d) => (
                <tr key={d.decile} className="border-t border-ink-100 dark:border-ink-800">
                  <td className="py-1 pr-3">{d.decile}</td>
                  <td className="py-1 pr-3">{formatInteger(d.n)}</td>
                  <td className="py-1 pr-3">{eff(d.predicted_uplift)}</td>
                  <td className="py-1">{d.observed_uplift === null ? t('uplift.tbl.tooFew') : eff(d.observed_uplift)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">
          <HelpTip id="runs.upliftPersuadable" />{' '}
          {t('uplift.segments', {
            persuadables: formatPercent(res.segments.persuadables, 0),
            neutral: formatPercent(res.segments.neutral, 0),
            dogs: formatPercent(res.segments.sleeping_dogs, 0),
          })}
        </p>
      </Card>

      {res.economics && (
        <Card header={t('uplift.econ')}>
          <p className="text-sm">
            {t('uplift.econBody', {
              share: formatPercent(res.economics.best_fraction, 0),
              best: formatNumber(res.economics.best_profit_per_1000, { maximumFractionDigits: 0 }),
              all: formatNumber(res.economics.contact_all_profit_per_1000, { maximumFractionDigits: 0 }),
            })}
          </p>
          {res.economics.best_interval?.profit_low != null && res.economics.best_interval.profit_high != null && (
            <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">
              {t('uplift.econRange', {
                low: formatNumber(res.economics.best_interval.profit_low, { maximumFractionDigits: 0 }),
                high: formatNumber(res.economics.best_interval.profit_high, { maximumFractionDigits: 0 }),
              })}
            </p>
          )}
        </Card>
      )}

      <Card
        header={
          <>
            {t('uplift.targets', { top: formatNumber(tg.top_percent, { maximumFractionDigits: 0 }) })}
          </>
        }
      >
        <p className="mb-2 text-sm">
          {t('uplift.targetsBody', {
            n: formatInteger(tg.selected),
            observed: eff(tg.observed_uplift),
            avg: eff(a.effect),
          })}
        </p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[28rem] text-left text-sm">
            <thead className="text-xs text-ink-500 dark:text-ink-400">
              <tr>
                <th className="py-1 pr-3 font-medium">{t('uplift.tbl.row')}</th>
                <th className="py-1 pr-3 font-medium">{t('uplift.tbl.uplift')}</th>
                {tg.shown_columns.map((c) => (
                  <th key={c} className="py-1 pr-3 font-medium">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {tg.rows.slice(0, SHOWN_ROWS).map((r) => (
                <tr key={r.row} className="border-t border-ink-100 dark:border-ink-800">
                  <td className="py-1 pr-3">{r.row}</td>
                  <td className="py-1 pr-3">{eff(r.uplift)}</td>
                  {tg.shown_columns.map((c) => (
                    <td key={c} className="py-1 pr-3">
                      {String(r.values[c] ?? '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Button className="mt-3" icon={Download} onClick={download}>
          {t('uplift.download', { count: tg.rows.length })}
        </Button>
      </Card>

      <p className="max-w-3xl text-xs text-ink-500 dark:text-ink-400">{t('uplift.caveat')}</p>
    </>
  );
}
