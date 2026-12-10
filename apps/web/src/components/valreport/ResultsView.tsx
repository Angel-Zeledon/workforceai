/** The stored numbers of a validation / monitoring report: test summary and each section. */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Card } from '@/components/ui/Card';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { formatDate, formatInteger, formatNumber, formatPercent } from '@/i18n/format';
import { LightPill } from './LightPill';
import { LIGHT_PILL, fmtValue } from './valreportFormat';
import type { Results, TestKey, TestRow } from './valreportTypes';

const TEST_HELP: Partial<Record<TestKey, HelpId>> = {
  auc: 'valreport.auc',
  ks: 'valreport.ks',
  calibration: 'valreport.calibration',
  calibration_ratio: 'valreport.calibration',
  rank_ordering: 'valreport.rankOrdering',
  psi_score: 'valreport.psi',
  csi_max: 'valreport.psi',
  auc_drop: 'valreport.oot',
  segment_auc_min: 'valreport.segments',
  sensitivity_max: 'valreport.sensitivity',
  override_rate: 'valreport.override',
};

const STRICT: TestKey[] = ['psi_score', 'csi_max', 'sensitivity_max'];

const SAMPLES = ['holdout', 'out_of_time', 'current'] as const;
type SampleKey = (typeof SAMPLES)[number] | 'development';

const PERF_KEYS = {
  classification: ['rows', 'positives', 'auc', 'gini', 'ks', 'ks_score', 'pr_auc', 'base_rate', 'pr_auc_lift', 'brier'],
  regression: ['rows', 'r2', 'mae', 'rmse', 'mape', 'mean_actual', 'mean_predicted'],
} as const;

function Table({ caption, head, children, min = '28rem' }: { caption: string; head: string[]; children: ReactNode; min?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-[13px]" style={{ minWidth: min }}>
        <caption className="sr-only">{caption}</caption>
        <thead className="text-xs text-ink-500 dark:text-ink-400">
          <tr>
            {head.map((h) => (
              <th key={h} scope="col" className="py-1 pr-3 font-medium">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="tabular-nums">{children}</tbody>
      </table>
    </div>
  );
}

const row = 'border-t border-ink-100 dark:border-ink-800';
const cell = 'py-1 pr-3';

function asSample(s: string): SampleKey {
  return s === 'out_of_time' || s === 'current' || s === 'development' ? s : 'holdout';
}

export function ResultsView({ results }: { results: Results }) {
  const { t } = useTranslation('valreport');
  const reg = results.task === 'regression';
  const perfCols = SAMPLES.filter((s) => results.performance[s]);
  const keys = PERF_KEYS[results.task];
  const cal = results.calibration;
  const rank = results.rank_ordering;
  const stab = results.stability;
  const sens = results.sensitivity;

  const detail = (r: TestRow): string => {
    if (r.light === 'grey' && r.reason) return t(`reasons.${r.reason}`);
    const parts: string[] = [];
    if (r.gini != null) parts.push(t('gini', { value: fmtValue(r.gini) }));
    if (r.column) parts.push(r.group ? `${r.column} = ${r.group}` : r.column);
    if (r.reference != null && r.current != null) parts.push(`${fmtValue(r.reference)} -> ${fmtValue(r.current)}`);
    return parts.join('; ');
  };

  return (
    <div className="space-y-4">
      <Card
        header={
          <>
            {t('summary')} <LightPill light={results.overall} />
            <span className="ml-auto text-xs font-normal text-ink-500 dark:text-ink-400">
              {t('computed', { date: formatDate(results.computed_at) })}
            </span>
          </>
        }
      >
        <Table caption={t('summary')} head={[t('test'), t('value'), t('result'), t('limits'), t('detail')]} min="36rem">
          {results.tests.map((r) => {
            const op = r.direction === 'higher' ? '>=' : STRICT.includes(r.key) ? '<' : '<=';
            const help = TEST_HELP[r.key];
            return (
              <tr key={r.key} className={row}>
                <td className={cell}>
                  <span className="inline-flex items-center gap-1">
                    {t(`tests.${r.key}`)}
                    {help && <HelpTip id={help} />}
                  </span>
                </td>
                <td className={cell}>{fmtValue(r.value)}</td>
                <td className={cell}>
                  <span className={LIGHT_PILL[r.light]}>{t(`light.${r.light}`)}</span>
                </td>
                <td className={`${cell} text-xs text-ink-500 dark:text-ink-400`}>
                  {op} {fmtValue(r.green)} / {op} {fmtValue(r.amber)}
                </td>
                <td className={`${cell} text-xs text-ink-600 dark:text-ink-300`}>{detail(r)}</td>
              </tr>
            );
          })}
        </Table>
      </Card>

      {results.data.samples.length > 0 && (
        <Card header={<>{t('data')}</>}>
          <Table caption={t('data')} head={[t('metric'), t('rows'), reg ? t('mean') : t('rate'), '']}>
            {results.data.samples.map((s) => (
              <tr key={s.sample} className={row}>
                <td className={cell}>{t(`samples.${asSample(s.sample)}`)}</td>
                <td className={cell}>{formatInteger(s.rows)}</td>
                <td className={cell}>{reg ? fmtValue(s.target_mean) : formatPercent(s.target_rate ?? null, 1)}</td>
                <td className={`${cell} text-xs text-ink-500`}>
                  {s.period ? `${formatDate(s.period.from, 'date')} - ${formatDate(s.period.to, 'date')}` : ''}
                </td>
              </tr>
            ))}
          </Table>
          {(results.data.exclusions.rows_without_target ?? 0) > 0 && (
            <p className="mt-2 text-xs text-ink-500 dark:text-ink-400">
              {t('exclusions', { count: results.data.exclusions.rows_without_target ?? 0 })}
            </p>
          )}
          {results.data.missing.length > 0 && (
            <p className="mt-2 text-xs text-ink-600 dark:text-ink-300">
              <span className="font-medium">{t('missing')}:</span>{' '}
              {results.data.missing.map((m) => `${m.column} ${formatPercent(m.missing, 1)}`).join(', ')}
            </p>
          )}
        </Card>
      )}

      {perfCols.length > 0 && (
        <Card header={<>{t('performance')}</>}>
          <Table caption={t('performance')} head={[t('metric'), ...perfCols.map((c) => t(`samples.${c}`))]}>
            {keys.map((k) => (
              <tr key={k} className={row}>
                <td className={`${cell} font-mono text-xs`}>{k}</td>
                {perfCols.map((c) => (
                  <td key={c} className={cell}>
                    {k === 'rows' || k === 'positives'
                      ? formatInteger(results.performance[c]?.[k] ?? null)
                      : fmtValue(results.performance[c]?.[k] ?? null)}
                  </td>
                ))}
              </tr>
            ))}
          </Table>
        </Card>
      )}

      {cal && cal.bands.length > 0 && (
        <Card
          header={
            <>
              {t('calibration')} <HelpTip id="valreport.calibration" />
            </>
          }
        >
          <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">
            {t('calibrationLead', { chi2: fmtValue(cal.hl_chi2 ?? null, 2), p: fmtValue(cal.hl_p ?? null, 4) })}
          </p>
          <Table
            caption={t('calibration')}
            head={[t('band'), t('scores'), t('rows'), t('expected'), t('observed'), t('binomial')]}
            min="32rem"
          >
            {cal.bands.map((b) => (
              <tr key={b.band} className={`${row} ${b.flag ? 'text-warn-700 dark:text-warn-400' : ''}`}>
                <td className={cell}>{b.band}</td>
                <td className={cell}>
                  {fmtValue(b.score_from)} - {fmtValue(b.score_to)}
                </td>
                <td className={cell}>{formatInteger(b.n)}</td>
                <td className={cell}>{formatPercent(b.expected_rate, 1)}</td>
                <td className={cell}>{formatPercent(b.observed_rate, 1)}</td>
                <td className={cell}>{fmtValue(b.binomial_p, 4)}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}

      {rank && rank.deciles.length > 0 && (
        <Card
          header={
            <>
              {t('rankOrdering')} <HelpTip id="valreport.rankOrdering" />
            </>
          }
        >
          <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('rankLead', { count: rank.breaks })}</p>
          <Table caption={t('rankOrdering')} head={[t('decile'), t('scores'), t('rows'), reg ? t('mean') : t('rate'), t('break')]}>
            {rank.deciles.map((d) => (
              <tr key={d.decile} className={`${row} ${d.break ? 'text-danger-700 dark:text-danger-400' : ''}`}>
                <td className={cell}>{d.decile}</td>
                <td className={cell}>
                  {fmtValue(d.score_from)} - {fmtValue(d.score_to)}
                </td>
                <td className={cell}>{formatInteger(d.n)}</td>
                <td className={cell}>{reg ? fmtValue(d.rate) : formatPercent(d.rate, 1)}</td>
                <td className={cell}>{d.break ? t('break') : ''}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}

      {(stab.score || stab.variables.length > 0) && (
        <Card
          header={
            <>
              {t('stability')} <HelpTip id="valreport.psi" />
            </>
          }
        >
          <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">
            {t('stabilityLead', { sample: t(`samples.${asSample(stab.comparison)}`) })}
          </p>
          {stab.score && (
            <p className="mb-2 text-[13px]">
              <span className="font-medium">{t('scorePsi')}:</span> {fmtValue(stab.score.psi)}
            </p>
          )}
          {stab.variables.length > 0 && (
            <Table caption={t('variables')} head={[t('column'), 'PSI / CSI']} min="18rem">
              {stab.variables.slice(0, 25).map((v) => (
                <tr key={v.column} className={row}>
                  <td className={cell}>{v.column}</td>
                  <td className={cell}>
                    <span className={v.psi < 0.1 ? '' : v.psi < 0.25 ? 'text-warn-700 dark:text-warn-400' : 'text-danger-700 dark:text-danger-400'}>
                      {fmtValue(v.psi)}
                    </span>
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      )}

      {results.segments.map((seg) => (
        <Card
          key={seg.column}
          header={
            <>
              {t('segmentsTitle')}: {seg.column} <HelpTip id="valreport.segments" />
            </>
          }
        >
          <Table
            caption={seg.column}
            head={reg ? [t('group'), t('rows'), t('mean'), 'MAE'] : [t('group'), t('rows'), t('rate'), 'AUC', 'KS']}
          >
            {seg.groups.map((g) => (
              <tr key={g.group} className={`${row} ${g.measured ? '' : 'text-ink-400'}`}>
                <td className={cell}>{g.group}</td>
                <td className={cell}>{formatInteger(g.n)}</td>
                {reg ? (
                  <>
                    <td className={cell}>{fmtValue(g.mean_actual ?? null)}</td>
                    <td className={cell}>{fmtValue(g.mae ?? null)}</td>
                  </>
                ) : (
                  <>
                    <td className={cell}>{formatPercent(g.rate ?? null, 1)}</td>
                    <td className={cell}>{fmtValue(g.auc ?? null)}</td>
                    <td className={cell}>{fmtValue(g.ks ?? null)}</td>
                  </>
                )}
              </tr>
            ))}
          </Table>
        </Card>
      ))}

      {sens && sens.drivers.length > 0 && (
        <Card
          header={
            <>
              {t('sensitivity')} <HelpTip id="valreport.sensitivity" />
            </>
          }
        >
          <p className="mb-2 text-xs text-ink-500 dark:text-ink-400">{t('sensitivityLead')}</p>
          <Table
            caption={t('sensitivity')}
            head={[t('column'), t('up'), t('down'), ...(sens.threshold != null ? [t('flips')] : [])]}
          >
            {sens.drivers.map((d) => (
              <tr key={d.column} className={row}>
                <td className={cell}>{d.column}</td>
                <td className={cell}>{formatNumber(d.mean_change_up ?? null, { maximumFractionDigits: 4 })}</td>
                <td className={cell}>{formatNumber(d.mean_change_down ?? null, { maximumFractionDigits: 4 })}</td>
                {sens.threshold != null && (
                  <td className={cell}>
                    {formatPercent(d.decision_flips_up ?? null, 1)} / {formatPercent(d.decision_flips_down ?? null, 1)}
                  </td>
                )}
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </div>
  );
}
