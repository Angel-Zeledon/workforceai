/** The stored data contract of a dataset: rules, freshness limit, checks, history, schedule and alerts. */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { contractsApi } from '@/api/transforms';
import type { ContractSpec, ContractViolation } from '@/api/transforms';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { ErrorLine, Field, inputCls, monoCls, statusPill, useT } from '@/components/transforms/common';
import { FreshnessPill } from '@/components/transforms/FreshnessPill';
import { currentLanguage } from '@/i18n';
import { readNumber, readWhole } from '@/lib/numberText';
import { formatDateTime } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';

const txt = (n: number | undefined) => (n === undefined ? '' : String(n));

export interface ContractForm {
  minRows: string;
  maxRows: string;
  change: string;
  sla: string;
  maxAge: string;
  dateColumn: string;
  columns: string;
}

/** The form's fields as a contract document (empty fields are left out). Pure, tested. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function buildSpec(
  f: ContractForm,
  labels = { minRows: 'min_rows', maxRows: 'max_rows', change: 'max_row_change_pct', sla: 'freshness_sla_hours', maxAge: 'max_age_hours' },
): ContractSpec {
  const cols = JSON.parse(f.columns || '[]') as ContractSpec['columns'];
  const minRows = readWhole(f.minRows, labels.minRows);
  const maxRows = readWhole(f.maxRows, labels.maxRows);
  const change = readNumber(f.change, labels.change);
  const sla = readNumber(f.sla, labels.sla);
  const maxAge = readNumber(f.maxAge, labels.maxAge);
  const spec: ContractSpec = {
    ...(minRows !== null ? { min_rows: minRows } : {}),
    ...(maxRows !== null ? { max_rows: maxRows } : {}),
    ...(change !== null ? { max_row_change_pct: change } : {}),
    ...(sla !== null ? { freshness_sla_hours: sla } : {}),
    ...(maxAge !== null ? { max_age_hours: maxAge } : {}),
    ...(f.dateColumn.trim() ? { date_column: f.dateColumn.trim() } : {}),
    ...(cols && cols.length ? { columns: cols } : {}),
  };
  return spec;
}

/** A stored contract as the form's fields. */
// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function specToForm(spec: ContractSpec): ContractForm {
  return {
    minRows: txt(spec.min_rows),
    maxRows: txt(spec.max_rows),
    change: txt(spec.max_row_change_pct),
    sla: txt(spec.freshness_sla_hours),
    maxAge: txt(spec.max_age_hours),
    dateColumn: spec.date_column ?? '',
    columns: JSON.stringify(spec.columns ?? [], null, 2),
  };
}

// eslint-disable-next-line react-refresh/only-export-components -- shared helper, same practice as the rest of the app
export function violationText(v: ContractViolation): string {
  return currentLanguage() === 'es' && v.message_es ? v.message_es : v.message;
}

export function DataContractCard({ dataSourceId, canWrite }: { dataSourceId: string; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const tt = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['contract', dataSourceId], queryFn: () => contractsApi.get(dataSourceId) });
  const checks = useQuery({
    queryKey: ['contract', dataSourceId, 'checks'],
    queryFn: () => contractsApi.checks(dataSourceId),
    enabled: !!q.data?.contract,
  });
  const c = q.data?.contract ?? null;
  const [f, setF] = useState<ContractForm>({ minRows: '', maxRows: '', change: '', sla: '', maxAge: '', dateColumn: '', columns: '[]' });
  const [alerts, setAlerts] = useState({ webhook: true, email: true });
  const [onRefresh, setOnRefresh] = useState(true);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!c) return;
    setF(specToForm(c.spec));
    setAlerts(c.alerts);
    setOnRefresh(c.check_on_refresh);
  }, [c]);

  const refresh = () => void qc.invalidateQueries({ queryKey: ['contract', dataSourceId] });
  const save = useMutation({
    mutationFn: () => {
      let spec: ContractSpec;
      try {
        spec = buildSpec(f, {
          minRows: tt('contract.minRows'),
          maxRows: tt('contract.maxRows'),
          change: tt('contract.change'),
          sla: tt('contract.sla'),
          maxAge: tt('contract.maxAge'),
        });
      } catch (e) {
        const message = e instanceof SyntaxError ? tt('contract.columnsJsonError') : (e as Error).message;
        setLocalError(message);
        return Promise.reject(new Error(message));
      }
      setLocalError(null);
      return contractsApi.put(dataSourceId, { spec, alerts, check_on_refresh: onRefresh });
    },
    onSuccess: refresh,
  });
  const check = useMutation({ mutationFn: () => contractsApi.check(dataSourceId), onSuccess: () => { refresh(); void qc.invalidateQueries({ queryKey: ['freshness'] }); } });
  const suggest = useMutation({ mutationFn: () => contractsApi.suggest(dataSourceId), onSuccess: (r) => setF(specToForm(r.spec)) });
  const remove = useMutation({ mutationFn: () => contractsApi.remove(dataSourceId), onSuccess: refresh });
  const schedule = useMutation({
    mutationFn: (frequency: 'off' | 'hourly' | 'daily' | 'weekly') => contractsApi.schedule(dataSourceId, { frequency }),
    onSuccess: refresh,
  });
  const violations = c?.last_violations ?? [];

  return (
    <>
      {dialog}
    <Card>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="h-section">{tt('contract.title')}</h2>
          <HelpTip id="transforms.contract" />
          {c?.last_status ? <span className={statusPill(c.last_status)}>{tt(`contract.status.${c.last_status}`)}</span> : null}
          <FreshnessPill value={q.data?.freshness} />
        </div>
        <p className="text-[13px] text-ink-600 dark:text-ink-300">{tt('contract.intro')}</p>
        <ErrorLine error={q.error} />

        {c?.last_checked_at ? (
          <p className="text-[12px] text-ink-500">
            {tt('contract.lastCheck', { when: formatDateTime(c.last_checked_at) })}
            {c.breach_since ? ` · ${tt('contract.breachSince', { when: formatDateTime(c.breach_since) })}` : ''}
          </p>
        ) : null}
        {violations.length ? (
          <ul className="space-y-1 text-[12.5px]" aria-label={tt('contract.violations')}>
            {violations.map((v, i) => (
              <li key={`${v.code}-${v.column}-${i}`} className="flex items-start gap-2">
                <span className={statusPill(v.severity === 'error' ? 'fail' : 'warn')}>{v.column ?? tt('contract.wholeTable')}</span>
                <span>{violationText(v)}</span>
              </li>
            ))}
          </ul>
        ) : null}

        <div className="grid gap-3 sm:grid-cols-3">
          <Field label={tt('contract.minRows')} htmlFor="dc-min" help="transforms.contractRows">
            <input id="dc-min" inputMode="numeric" className={inputCls} value={f.minRows} disabled={!canWrite} onChange={(e) => setF({ ...f, minRows: e.target.value })} />
          </Field>
          <Field label={tt('contract.maxRows')} htmlFor="dc-max">
            <input id="dc-max" inputMode="numeric" className={inputCls} value={f.maxRows} disabled={!canWrite} onChange={(e) => setF({ ...f, maxRows: e.target.value })} />
          </Field>
          <Field label={tt('contract.change')} htmlFor="dc-change" help="transforms.contractChange">
            <input id="dc-change" inputMode="decimal" className={inputCls} value={f.change} disabled={!canWrite} onChange={(e) => setF({ ...f, change: e.target.value })} />
          </Field>
          <Field label={tt('contract.sla')} htmlFor="dc-sla" help="transforms.freshness" hint={tt('contract.slaHint')}>
            <input id="dc-sla" inputMode="decimal" className={inputCls} value={f.sla} disabled={!canWrite} onChange={(e) => setF({ ...f, sla: e.target.value })} />
          </Field>
          <Field label={tt('contract.maxAge')} htmlFor="dc-age" help="transforms.contractAge">
            <input id="dc-age" inputMode="decimal" className={inputCls} value={f.maxAge} disabled={!canWrite} onChange={(e) => setF({ ...f, maxAge: e.target.value })} />
          </Field>
          <Field label={tt('contract.dateColumn')} htmlFor="dc-date">
            <input id="dc-date" className={inputCls} value={f.dateColumn} disabled={!canWrite} onChange={(e) => setF({ ...f, dateColumn: e.target.value })} />
          </Field>
        </div>
        <Field label={tt('contract.columns')} htmlFor="dc-cols" help="transforms.contractColumns" hint={tt('contract.columnsHint')}>
          <textarea id="dc-cols" className={`${monoCls} min-h-[100px]`} spellCheck={false} value={f.columns} disabled={!canWrite} onChange={(e) => setF({ ...f, columns: e.target.value })} />
        </Field>

        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-[13px]">
          <span className="inline-flex items-center gap-2">
            <Switch checked={onRefresh} disabled={!canWrite} onChange={setOnRefresh} aria-label={tt('contract.onRefresh')} />
            {tt('contract.onRefresh')}
          </span>
          <span className="inline-flex items-center gap-2">
            <Switch checked={alerts.webhook} disabled={!canWrite} onChange={(v) => setAlerts({ ...alerts, webhook: v })} aria-label={tt('contract.alertWebhook')} />
            {tt('contract.alertWebhook')}
          </span>
          <span className="inline-flex items-center gap-2">
            <Switch checked={alerts.email} disabled={!canWrite} onChange={(v) => setAlerts({ ...alerts, email: v })} aria-label={tt('contract.alertEmail')} />
            {tt('contract.alertEmail')}
          </span>
          <HelpTip id="transforms.contractAlerts" />
        </div>

        {c ? (
          <Field label={tt('contract.schedule')} htmlFor="dc-sched" help="transforms.contractSchedule" hint={c.schedule.next_run_at ? tt('contract.nextRun', { when: formatDateTime(c.schedule.next_run_at) }) : undefined}>
            <Select
              id="dc-sched"
              value={c.schedule.frequency}
              disabled={!canWrite || schedule.isPending}
              onChange={(v) => schedule.mutate(v as 'off' | 'hourly' | 'daily' | 'weekly')}
              options={(['off', 'hourly', 'daily', 'weekly'] as const).map((v) => ({ value: v, label: tt(`contract.freq.${v}`) }))}
            />
          </Field>
        ) : null}

        <ErrorLine error={save.error ?? check.error ?? suggest.error ?? remove.error ?? schedule.error} />
        {localError ? <p role="alert" className="text-[13px] text-red-600">{localError}</p> : null}
        {canWrite ? (
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" disabled={save.isPending} onClick={() => save.mutate()}>
              {c ? tt('contract.save') : tt('contract.create')}
            </Button>
            <Button disabled={suggest.isPending} onClick={() => suggest.mutate()}>
              {tt('contract.suggest')}
            </Button>
            {c ? (
              <Button disabled={check.isPending} onClick={() => check.mutate()}>
                {tt('contract.check')}
              </Button>
            ) : null}
            {c ? (
              <Button onClick={() => { ask({ kind: 'remove', body: tt('contract.removeConfirm'), onConfirm: () => remove.mutate() }); }}>{tt('contract.remove')}</Button>
            ) : null}
          </div>
        ) : null}
        {suggest.isSuccess ? <p className="text-[12px] text-ink-500">{tt('contract.suggested')}</p> : null}

        {checks.data && checks.data.length ? (
          <div className="space-y-1">
            <h3 className="text-[12.5px] font-medium">{tt('contract.history')}</h3>
            <ul className="space-y-1 text-[12px]">
              {checks.data.slice(0, 8).map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-2">
                  <span className={statusPill(r.status)}>{tt(`contract.status.${r.status}`)}</span>
                  <span>{r.created_at ? formatDateTime(r.created_at) : ''}</span>
                  <span className="text-ink-500">{tt(`contract.trigger.${r.trigger}`, { defaultValue: r.trigger })}</span>
                  {r.violations.length ? <span className="text-ink-500">{tt('contract.violationCount', { count: r.violations.length })}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </Card>
    </>
  );
}
