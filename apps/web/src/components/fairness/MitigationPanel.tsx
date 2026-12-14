/**
 * Bias mitigation of a yes/no model: pick the protected column and a method
 * (reweighing, or a cut-off per group), see the gap between groups before and
 * after on the labelled holdout, and open earlier attempts. Nothing is
 * deployed and no decision rule changes; a new model is only added to the run.
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/errors';
import { modelBreadthApi, type MitigationResult } from '@/api/modelBreadth';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { EMPTY_VALUE, formatDateTime, formatInteger, formatPercent } from '@/i18n/format';
import { AGE_BINS, defaultColumn, groupRows, parseBins, targetGap } from './mitigation.helpers';

const pct = (v: number | null | undefined) => (v == null ? EMPTY_VALUE : formatPercent(v));

function Result({ runId, r }: { runId: string; r: MitigationResult }) {
  const { t } = useTranslation('settings');
  const gap = targetGap(r);
  return (
    <div className="mt-4 space-y-3 text-sm" data-testid="mitigation-result">
      <p className="flex flex-wrap items-center gap-2">
        <span>
          {t(gap.key === 'tpr_gap' ? 'breadth.mitigation.gapTpr' : 'breadth.mitigation.gap')}:{' '}
          {t('breadth.mitigation.before')} <strong>{pct(gap.before)}</strong>, {t('breadth.mitigation.after')}{' '}
          <strong>{pct(gap.after)}</strong>
        </span>
        {r.improved === true ? <span className="pill-success">{t('breadth.mitigation.improved')}</span> : null}
        {r.improved === false ? <span className="pill-warn">{t('breadth.mitigation.notImproved')}</span> : null}
      </p>
      <p className="text-ink-600 dark:text-ink-300">
        {t('breadth.mitigation.accuracy')}: {t('breadth.mitigation.before')} {pct(r.before.accuracy)}, {t('breadth.mitigation.after')}{' '}
        {pct(r.after.accuracy)}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" aria-label={t('breadth.mitigation.groups')}>
          <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
            <tr>
              <th className="px-2 py-1 font-medium">{t('breadth.mitigation.col.group')}</th>
              <th className="px-2 py-1 font-medium">{t('breadth.mitigation.col.rows')}</th>
              <th className="px-2 py-1 font-medium">{t('breadth.mitigation.col.selection')}</th>
              <th className="px-2 py-1 font-medium">{t('breadth.mitigation.col.tpr')}</th>
            </tr>
          </thead>
          <tbody>
            {groupRows(r).map((g) => (
              <tr key={g.group} className="border-t border-ink-100 dark:border-ink-800">
                <td className="px-2 py-1 font-mono text-xs" data-i18n-ignore>{g.group}</td>
                <td className="px-2 py-1">{formatInteger(g.n)}</td>
                <td className="px-2 py-1">{pct(g.before?.selection_rate)} → {pct(g.after?.selection_rate)}</td>
                <td className="px-2 py-1">{pct(g.before?.tpr)} → {pct(g.after?.tpr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {r.new_trial_id ? (
        <p>
          {t('breadth.mitigation.newModel')}{' '}
          <Link className="text-accent-700 hover:underline dark:text-accent-300" to={`/runs/${runId}/trials/${r.new_trial_id}`}>
            {t('breadth.mitigation.openModel')}
          </Link>
        </p>
      ) : null}
      {r.warnings.map((w) => (
        <p key={w} className="text-warn-700 dark:text-warn-400">
          {t(`breadth.mitigation.warn.${w}` as 'breadth.mitigation.warn.mitigation_small_holdout', { defaultValue: w })}
        </p>
      ))}
    </div>
  );
}

export function MitigationPanel({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const options = useQuery({
    queryKey: ['mitigations', runId, trialId],
    queryFn: () => modelBreadthApi.mitigations(runId, trialId),
  });
  const o = options.data;
  const [column, setColumn] = useState('');
  const [bins, setBins] = useState('');
  const [method, setMethod] = useState<'reweighing' | 'threshold_optimizer'>('reweighing');
  const [criterion, setCriterion] = useState<'demographic_parity' | 'equal_opportunity'>('demographic_parity');
  const [positive, setPositive] = useState('');
  const [save, setSave] = useState(true);
  const [openId, setOpenId] = useState<string | null>(null);

  const picked = column || (o ? defaultColumn(o.candidates) : '');
  const cand = o?.candidates.find((c) => c.column === picked);
  useEffect(() => {
    // Age columns come with cut points so the groups are readable.
    setBins(cand?.is_age ? AGE_BINS : '');
  }, [cand?.column, cand?.is_age]);
  const parsedBins = parseBins(bins);

  const apply = useMutation({
    mutationFn: () =>
      modelBreadthApi.mitigate(runId, trialId, {
        method,
        column: picked,
        ...(parsedBins && parsedBins !== 'invalid' ? { bins: parsedBins } : {}),
        ...(positive ? { positive_class: positive } : {}),
        ...(method === 'threshold_optimizer' ? { criterion, save_model: save } : {}),
      }),
    onSuccess: () => {
      setOpenId(null);
      void qc.invalidateQueries({ queryKey: ['mitigations', runId, trialId] });
    },
  });
  const opened = useQuery({
    queryKey: ['mitigation', openId],
    queryFn: () => modelBreadthApi.mitigation(openId as string),
    enabled: !!openId,
  });
  const shown = openId ? opened.data : apply.data;

  return (
    <Card header={<WithHelp id="runs.mitigation">{t('breadth.mitigation.title')}</WithHelp>}>
      {options.isLoading ? <p className="text-sm text-ink-500">{t('breadth.mitigation.loading')}</p> : null}
      {options.isError ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(options.error)}</p> : null}
      {o && !o.supported ? <p className="text-sm text-ink-600 dark:text-ink-300">{t('breadth.mitigation.unsupported')}</p> : null}
      {o?.is_mitigated ? <p className="text-sm text-ink-600 dark:text-ink-300">{t('breadth.mitigation.isMitigated')}</p> : null}
      {o && o.supported ? (
        <form
          className="grid gap-3 sm:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            apply.mutate();
          }}
        >
          <HelpField label={t('breadth.mitigation.column')} help="runs.mitigationColumn">
            {(id) => (
              <select id={id} className="input w-full" value={picked} onChange={(e) => setColumn(e.target.value)}>
                {o.candidates.map((c) => (
                  <option key={c.column} value={c.column}>
                    {c.suggested ? `${c.column} ${t('breadth.mitigation.suggested')}` : c.column}
                  </option>
                ))}
              </select>
            )}
          </HelpField>
          {cand?.kind === 'numeric' ? (
            <HelpField
              label={t('breadth.mitigation.bins')}
              help="runs.mitigationBins"
              hint={parsedBins === 'invalid' ? <span role="alert" className="text-danger-700 dark:text-danger-400">{t('breadth.mitigation.binsInvalid')}</span> : undefined}
            >
              {(id) => (
                <input
                  id={id}
                  className="input w-full font-mono"
                  value={bins}
                  onChange={(e) => setBins(e.target.value)}
                  placeholder={AGE_BINS}
                  aria-invalid={parsedBins === 'invalid'}
                />
              )}
            </HelpField>
          ) : (
            <span />
          )}
          <HelpField label={t('breadth.mitigation.method')} help="runs.mitigationMethod">
            {(id) => (
              <select id={id} className="input w-full" value={method} onChange={(e) => setMethod(e.target.value as typeof method)}>
                <option value="reweighing">{t('breadth.mitigation.reweighing')}</option>
                <option value="threshold_optimizer">{t('breadth.mitigation.threshold')}</option>
              </select>
            )}
          </HelpField>
          <HelpField label={t('breadth.mitigation.positive')} help="runs.mitigationPositive">
            {(id) => (
              <select id={id} className="input w-full" value={positive} onChange={(e) => setPositive(e.target.value)}>
                <option value="">{t('breadth.mitigation.positiveDefault', { value: o.default_positive_class ?? EMPTY_VALUE })}</option>
                {o.classes.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            )}
          </HelpField>
          {method === 'threshold_optimizer' ? (
            <>
              <HelpField label={t('breadth.mitigation.criterion')} help="runs.mitigationCriterion">
                {(id) => (
                  <select id={id} className="input w-full" value={criterion} onChange={(e) => setCriterion(e.target.value as typeof criterion)}>
                    <option value="demographic_parity">{t('breadth.mitigation.parity')}</option>
                    <option value="equal_opportunity">{t('breadth.mitigation.opportunity')}</option>
                  </select>
                )}
              </HelpField>
              <div className="flex items-center gap-2 text-sm">
                <Checkbox checked={save} onChange={setSave} aria-label={t('breadth.mitigation.saveModel')} />
                <span>{t('breadth.mitigation.saveModel')}</span>
                <HelpTip id="runs.mitigationSave" />
              </div>
            </>
          ) : null}
          <div className="sm:col-span-2">
            <Button type="submit" variant="primary" disabled={!picked || apply.isPending || parsedBins === 'invalid'}>
              {apply.isPending ? t('breadth.mitigation.applying') : t('breadth.mitigation.apply')}
            </Button>
          </div>
        </form>
      ) : null}
      {apply.error ? <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">{errorMessage(apply.error)}</p> : null}
      {opened.error ? <p role="alert" className="mt-2 text-sm text-danger-700 dark:text-danger-400">{errorMessage(opened.error)}</p> : null}
      {shown ? <Result runId={runId} r={shown} /> : null}
      {o && o.items.length > 0 ? (
        <section className="mt-4" aria-labelledby="mit-history">
          <h4 id="mit-history" className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('breadth.mitigation.history')}</h4>
          <ul className="mt-1 divide-y divide-ink-100 text-sm dark:divide-ink-800">
            {o.items.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center gap-2 py-1.5">
                <span className="font-mono text-xs" data-i18n-ignore>{i.column ?? EMPTY_VALUE}</span>
                <span>{i.method === 'reweighing' ? t('breadth.mitigation.reweighing') : t('breadth.mitigation.threshold')}</span>
                <span className="text-xs text-ink-500">{formatDateTime(i.created_at)}</span>
                {i.improved === true ? <span className="pill-success">{t('breadth.mitigation.improved')}</span> : null}
                {i.improved === false ? <span className="pill-warn">{t('breadth.mitigation.notImproved')}</span> : null}
                <Button onClick={() => setOpenId(i.id)}>{t('breadth.mitigation.view')}</Button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </Card>
  );
}
