/**
 * Data contract check on a dataset: what the columns, types, empty cells,
 * ranges, allowed values, minimum rows and freshness should look like, and
 * which of those the data breaks right now. Read only: nothing is stored
 * (values are checked on a sample of at most 100 000 rows).
 */
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { FileCheck2, Plus, Trash2 } from 'lucide-react';
import { dataContractsApi, type ContractDtype } from '@/api/dataContracts';
import type { DatasetColumn } from '@/api/endpoints';
import { errorMessage } from '@/api/errors';
import { HelpField } from '@/components/HelpField';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';
import {
  DTYPES,
  EMPTY_FORM,
  bySeverity,
  buildContract,
  formProblem,
  newRow,
  seedFromColumns,
  type ContractForm,
  type ContractRow,
} from './contract.helpers';

export interface ContractCheckCardProps {
  dataSourceId: string;
  /** Columns of the dataset (from its profile): "Start from this dataset" fills the form with them. */
  columns?: readonly DatasetColumn[];
}

export function ContractCheckCard({ dataSourceId, columns }: ContractCheckCardProps) {
  const { t, i18n } = useTranslation('data');
  const [form, setForm] = useState<ContractForm>(EMPTY_FORM);
  const [tried, setTried] = useState(false);
  const es = i18n.language.startsWith('es');
  const problem = formProblem(form);
  const check = useMutation({
    mutationFn: () => dataContractsApi.check(dataSourceId, buildContract(form)),
  });

  const setRow = (key: number, patch: Partial<ContractRow>) =>
    setForm((f) => ({ ...f, rows: f.rows.map((r) => (r.key === key ? { ...r, ...patch } : r)) }));

  function run() {
    if (problem) {
      setTried(true);
      return;
    }
    setTried(false);
    check.mutate();
  }

  const res = check.data;
  const violations = res ? bySeverity(res.violations) : [];
  return (
    <Card
      header={
        <>
          <FileCheck2 className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="data.contractCheck">{t('contract.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('contract.lead')}</p>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => setForm((f) => ({ ...f, rows: seedFromColumns(columns ?? []) }))} disabled={!columns || columns.length === 0}>
            {t('contract.seed')}
          </Button>
          <Button icon={Plus} onClick={() => setForm((f) => ({ ...f, rows: [...f.rows, newRow()] }))}>
            {t('contract.addColumn')}
          </Button>
        </div>

        {form.rows.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-label={t('contract.columns')}>
              <thead className="text-left text-xs text-ink-500 dark:text-ink-400">
                <tr>
                  <th className="px-1 py-1 font-medium">{t('contract.col.name')}</th>
                  <th className="px-1 py-1 font-medium"><WithHelp id="data.contractType">{t('contract.col.type')}</WithHelp></th>
                  <th className="px-1 py-1 font-medium"><WithHelp id="data.contractNullable">{t('contract.col.nullable')}</WithHelp></th>
                  <th className="px-1 py-1 font-medium"><WithHelp id="data.contractRange">{t('contract.col.min')}</WithHelp></th>
                  <th className="px-1 py-1 font-medium">{t('contract.col.max')}</th>
                  <th className="px-1 py-1 font-medium"><WithHelp id="data.contractAllowed">{t('contract.col.allowed')}</WithHelp></th>
                  <th className="px-1 py-1 font-medium"><WithHelp id="data.contractRegex">{t('contract.col.regex')}</WithHelp></th>
                  <th className="px-1 py-1" />
                </tr>
              </thead>
              <tbody>
                {form.rows.map((r, i) => (
                  <tr key={r.key} className="border-t border-ink-100 align-top dark:border-ink-800">
                    <td className="px-1 py-1">
                      <input className="input w-36 font-mono text-xs" aria-label={t('contract.col.nameN', { n: i + 1 })} value={r.name} onChange={(e) => setRow(r.key, { name: e.target.value })} />
                    </td>
                    <td className="px-1 py-1">
                      <select className="input text-xs" aria-label={t('contract.col.typeN', { n: i + 1 })} value={r.dtype} onChange={(e) => setRow(r.key, { dtype: e.target.value as ContractDtype })}>
                        {DTYPES.map((d) => (
                          <option key={d} value={d}>{t(`contract.dtype.${d}`)}</option>
                        ))}
                      </select>
                    </td>
                    <td className="px-1 py-2">
                      <Checkbox checked={r.nullable} onChange={(v) => setRow(r.key, { nullable: v })} aria-label={t('contract.col.nullableN', { n: i + 1 })} />
                    </td>
                    <td className="px-1 py-1">
                      <input className="input w-20 text-xs" inputMode="decimal" aria-label={t('contract.col.minN', { n: i + 1 })} value={r.min} disabled={r.dtype === 'str' || r.dtype === 'bool'} onChange={(e) => setRow(r.key, { min: e.target.value })} />
                    </td>
                    <td className="px-1 py-1">
                      <input className="input w-20 text-xs" inputMode="decimal" aria-label={t('contract.col.maxN', { n: i + 1 })} value={r.max} disabled={r.dtype === 'str' || r.dtype === 'bool'} onChange={(e) => setRow(r.key, { max: e.target.value })} />
                    </td>
                    <td className="px-1 py-1">
                      <input className="input w-32 text-xs" aria-label={t('contract.col.allowedN', { n: i + 1 })} placeholder={t('contract.allowedPlaceholder')} value={r.allowed} onChange={(e) => setRow(r.key, { allowed: e.target.value })} />
                    </td>
                    <td className="px-1 py-1">
                      <input className="input w-28 font-mono text-xs" aria-label={t('contract.col.regexN', { n: i + 1 })} value={r.regex} disabled={r.dtype !== 'str'} onChange={(e) => setRow(r.key, { regex: e.target.value })} />
                    </td>
                    <td className="px-1 py-1">
                      <button type="button" className="rounded p-1 text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800" aria-label={t('contract.removeColumn', { n: i + 1 })} onClick={() => setForm((f) => ({ ...f, rows: f.rows.filter((x) => x.key !== r.key) }))}>
                        <Trash2 className="h-4 w-4" aria-hidden />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}

        <div className="grid gap-3 sm:grid-cols-3">
          <HelpField label={t('contract.minRows')} help="data.contractMinRows">
            {(id) => <input id={id} className="input w-full" inputMode="numeric" value={form.minRows} onChange={(e) => setForm((f) => ({ ...f, minRows: e.target.value }))} />}
          </HelpField>
          <HelpField label={t('contract.dateColumn')} help="data.contractFreshness">
            {(id) => <input id={id} className="input w-full font-mono" value={form.dateColumn} onChange={(e) => setForm((f) => ({ ...f, dateColumn: e.target.value }))} />}
          </HelpField>
          <HelpField label={t('contract.maxAge')} help="data.contractFreshness">
            {(id) => <input id={id} className="input w-full" inputMode="decimal" value={form.maxAgeHours} onChange={(e) => setForm((f) => ({ ...f, maxAgeHours: e.target.value }))} />}
          </HelpField>
        </div>

        {tried && problem ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{t(`contract.problem.${problem}`)}</p> : null}
        {check.error ? <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(check.error)}</p> : null}

        <Button variant="primary" onClick={run} disabled={check.isPending}>
          {check.isPending ? t('contract.checking') : t('contract.check')}
        </Button>

        {res ? (
          <div className="space-y-3" aria-live="polite" data-testid="contract-result">
            <p className="flex flex-wrap items-center gap-2 text-sm">
              <span className={res.ok ? 'pill-success' : 'pill-danger'}>{res.ok ? t('contract.passes') : t('contract.fails')}</span>
              <span className="text-ink-600 dark:text-ink-300">
                {t('contract.rows', { checked: formatInteger(res.rows_checked), total: formatInteger(res.rows) })}
              </span>
              {res.sampled ? <span className="text-xs text-ink-500">{t('contract.sampled')}</span> : null}
            </p>
            {violations.length === 0 ? (
              <p className="text-sm text-ink-600 dark:text-ink-300">{t('contract.noViolations')}</p>
            ) : (
              <ul className="divide-y divide-ink-100 text-sm dark:divide-ink-800" aria-label={t('contract.violations')}>
                {violations.map((v, i) => (
                  <li key={`${v.code}-${v.column ?? ''}-${i}`} className="flex flex-wrap items-center gap-2 py-1.5">
                    <span className={v.severity === 'error' ? 'pill-danger' : 'pill-warn'}>{t(`contract.severity.${v.severity}`)}</span>
                    {v.column ? <span className="font-mono text-xs" data-i18n-ignore>{v.column}</span> : null}
                    <span>{es ? v.message_es : v.message}</span>
                    {v.count > 0 ? <span className="text-xs text-ink-500">{t('contract.count', { count: v.count, n: formatInteger(v.count) })}</span> : null}
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
