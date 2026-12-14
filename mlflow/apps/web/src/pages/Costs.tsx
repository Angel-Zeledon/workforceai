/**
 * Workspace settings, "Costs": what your own compute costs.
 *
 * The product is licensed, not metered, so prices are the customer's own: unit
 * prices per compute target, usage measured from workers, agents, notebooks and
 * deployments, AI gateway tokens alongside, monthly budgets that alert (and can
 * pause new runs), and a report of idle resources.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Download } from 'lucide-react';
import { errorMessage } from '@/api/client';
import {
  costsApi,
  downloadFile,
  formatMoney,
  periodStart,
  type BudgetCreate,
  type BudgetState,
  type CostBudget,
  type CostPrice,
} from '@/api/costs';
import { AgentCostsSection } from '@/components/agentrt/AgentCostsSection';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { formatDecimal } from '@/i18n/format';
import { useConfirmAction } from '@/components/useConfirmAction';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

type Period = 'month' | 'days30' | 'days90';
type Group = 'kind' | 'project' | 'experiment' | 'user' | 'target' | 'day' | 'month';
const GROUPS: Group[] = ['kind', 'project', 'experiment', 'user', 'target', 'day', 'month'];
const TARGETS = ['default', 'server', 'agent', 'notebook', 'deployment'] as const;
const STATE_PILL: Record<BudgetState, string> = {
  ok: 'pill-success',
  warn: 'pill-warn',
  exceeded: 'pill-danger',
  disabled: 'pill-neutral',
};

/** Percent of a budget used, clamped for a progress bar. */
// eslint-disable-next-line react-refresh/only-export-components
export function barWidth(percent: number): number {
  if (!Number.isFinite(percent) || percent < 0) return 0;
  return Math.min(100, percent);
}

function Summary({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const [period, setPeriod] = useState<Period>('month');
  const [group, setGroup] = useState<Group>('kind');
  const start = periodStart(period);
  const q = useQuery({
    queryKey: ['costs', wsId, 'summary', period, group],
    queryFn: () => costsApi.summary(wsId, { start, group_by: group }),
    retry: false,
  });
  const exportCsv = useMutation({
    mutationFn: () => downloadFile(costsApi.csvUrl(wsId, { start }), 'costs.csv'),
  });
  const data = q.data;
  const label = (key: string) =>
    group === 'kind' && ['trial', 'notebook', 'deployment', 'llm'].includes(key)
      ? t(`costs.kinds.${key as 'trial'}`)
      : key;
  return (
    <section aria-labelledby="costs-summary" className="space-y-3">
      <SectionHeader
        id="costs-summary"
        title={t('costs.title')}
        description={t('costs.subtitle')}
        action={
          <Button icon={Download} onClick={() => exportCsv.mutate()} disabled={exportCsv.isPending}>
            {t('costs.summary.exportCsv')}
          </Button>
        }
      />
      <div className="flex flex-wrap gap-3">
        <HelpLabel help="workspace.cstPeriod" label={<span className="field">{t('costs.period.label')}</span>} className="text-sm">
          
          <select className="input" value={period} onChange={(e) => setPeriod(e.target.value as Period)}>
            {(['month', 'days30', 'days90'] as const).map((p) => (
              <option key={p} value={p}>
                {t(`costs.period.${p}`)}
              </option>
            ))}
          </select>
        </HelpLabel>
        <HelpLabel help="workspace.cstGroupBy" label={<span className="field">{t('costs.groupBy.label')}</span>} className="text-sm">
          
          <select className="input" value={group} onChange={(e) => setGroup(e.target.value as Group)}>
            {GROUPS.map((g) => (
              <option key={g} value={g}>
                {t(`costs.groupBy.${g}`)}
              </option>
            ))}
          </select>
        </HelpLabel>
      </div>
      {q.error && <ErrorBanner error={q.error} />}
      {data && (
        <>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              [t('costs.summary.total'), formatMoney(data.total, data.currency)],
              [t('costs.summary.compute'), formatMoney(data.compute_total, data.currency)],
              [t('costs.summary.llm'), formatMoney(data.llm_total, 'USD')],
              [t('costs.summary.cpuHours'), formatDecimal(data.cpu_hours, 2)],
              [t('costs.summary.gpuHours'), formatDecimal(data.gpu_hours, 2)],
              [t('costs.summary.memHours'), formatDecimal(data.mem_gb_hours, 2)],
            ].map(([k, v]) => (
              <Card key={k}>
                <dt className="text-xs text-ink-500 dark:text-ink-400">{k}</dt>
                <dd className="text-lg font-semibold text-ink-900 dark:text-ink-50">{v}</dd>
              </Card>
            ))}
          </dl>
          {data.total === 0 && data.cpu_hours > 0 && (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('costs.summary.unpriced')}</p>
          )}
          {data.items.length === 0 ? (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('costs.summary.empty')}</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-ink-500 dark:text-ink-400">
                    <th className="py-1.5 pr-3">{t('costs.summary.name')}</th>
                    <th className="py-1.5 pr-3 text-right">{t('costs.summary.cost')}</th>
                    <th className="py-1.5 pr-3 text-right">{t('costs.summary.llmCost')}</th>
                    <th className="py-1.5 pr-3 text-right">{t('costs.summary.cpuHours')}</th>
                    <th className="py-1.5 pr-3 text-right">{t('costs.summary.gpuHours')}</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((i) => (
                    <tr key={i.key} className="border-t border-ink-100 dark:border-ink-800">
                      <td className="py-1.5 pr-3">{i.key ? label(i.name ?? i.key) : t('costs.summary.none')}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{formatMoney(i.cost, data.currency)}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{formatMoney(i.llm_cost, 'USD')}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{formatDecimal(i.cpu_hours, 2)}</td>
                      <td className="py-1.5 pr-3 text-right tabular-nums">{formatDecimal(i.gpu_hours, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

const PRICE_HELP = {
  cpu_hour: 'workspace.cstCpuHour',
  gpu_hour: 'workspace.cstGpuHour',
  mem_gb_hour: 'workspace.cstMemHour',
  default_cpu_cores: 'workspace.cstDefaultCores',
  default_mem_gb: 'workspace.cstDefaultMem',
  currency: 'workspace.cstCurrency',
} as const;

function PriceRow({ wsId, target, price }: { wsId: string; target: string; price?: CostPrice }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const [form, setForm] = useState({
    cpu_hour: price?.cpu_hour ?? 0,
    gpu_hour: price?.gpu_hour ?? 0,
    mem_gb_hour: price?.mem_gb_hour ?? 0,
    default_cpu_cores: price?.default_cpu_cores ?? 1,
    default_mem_gb: price?.default_mem_gb ?? 1,
    currency: price?.currency ?? 'USD',
  });
  const save = useMutation({
    mutationFn: () => costsApi.putPrice(wsId, target, form),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['costs', wsId] }),
  });
  const remove = useMutation({
    mutationFn: () => costsApi.deletePrice(wsId, target),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['costs', wsId] }),
  });
  const num = (key: keyof typeof form, label: string) => (
    <HelpLabel help={PRICE_HELP[key]} label={<span className="field">{label}</span>} className="text-xs">
      <input
        className="input w-24"
        type="number"
        min={0}
        step="any"
        aria-label={`${t(`costs.prices.targets.${target as 'default'}`)} ${label}`}
        value={form[key] as number}
        onChange={(e) => setForm({ ...form, [key]: Number(e.target.value) })}
      />
    </HelpLabel>
  );
  return (
    <>
      {dialog}
    <div className="flex flex-wrap items-end gap-3 border-t border-ink-100 py-3 dark:border-ink-800">
      <div className="w-44 text-sm font-medium">{t(`costs.prices.targets.${target as 'default'}`)}</div>
      {num('cpu_hour', t('costs.prices.cpuHour'))}
      {num('gpu_hour', t('costs.prices.gpuHour'))}
      {num('mem_gb_hour', t('costs.prices.memHour'))}
      {(target === 'notebook' || target === 'deployment') && (
        <>
          {num('default_cpu_cores', t('costs.prices.cores'))}
          {num('default_mem_gb', t('costs.prices.memGb'))}
        </>
      )}
      <HelpLabel help="workspace.cstCurrency" label={<span className="field">{t('costs.prices.currency')}</span>} className="text-xs">
        
        <input
          className="input w-16 uppercase"
          maxLength={3}
          value={form.currency}
          onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })}
        />
      </HelpLabel>
      <Button variant="primary" onClick={() => save.mutate()} disabled={save.isPending}>
        {t('costs.prices.save')}
      </Button>
      {price && (
        <Button onClick={() => ask({ kind: 'remove', onConfirm: () => remove.mutate() })} disabled={remove.isPending}>
          {t('costs.prices.remove')}
        </Button>
      )}
      {save.isSuccess && <span className="text-xs text-success-600">{t('costs.prices.saved')}</span>}
      {(save.error || remove.error) && <p className="error w-full">{errorMessage(save.error ?? remove.error)}</p>}
    </div>
    </>
  );
}

function Prices({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const q = useQuery({ queryKey: ['costs', wsId, 'prices'], queryFn: () => costsApi.prices(wsId) });
  const byTarget = new Map((q.data?.prices ?? []).map((p) => [p.target, p]));
  return (
    <section aria-labelledby="costs-prices" className="space-y-2">
      <SectionHeader
        id="costs-prices"
        title={t('costs.prices.title')}
        description={t('costs.prices.hint')}
        help={<HelpTip id="workspace.costPrices" />}
      />
      {q.error && <ErrorBanner error={q.error} />}
      {q.data &&
        TARGETS.map((target) => (
          <PriceRow key={`${target}:${byTarget.get(target)?.id ?? 'new'}`} wsId={wsId} target={target} price={byTarget.get(target)} />
        ))}
    </section>
  );
}

function BudgetCard({ wsId, b }: { wsId: string; b: CostBudget }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const del = useMutation({
    mutationFn: () => costsApi.deleteBudget(b.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['costs', wsId] }),
  });
  return (
    <>
      {dialog}
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="font-medium">{b.name}</div>
          <div className="text-xs text-ink-500 dark:text-ink-400">{t(`costs.budgets.scopes.${b.scope_kind}`)}</div>
        </div>
        <span className={`${STATE_PILL[b.state]}`}>{t(`costs.budgets.state.${b.state}`)}</span>
      </div>
      <div
        role="progressbar"
        aria-valuenow={Math.round(barWidth(b.percent))}
        aria-valuemin={0}
        aria-valuemax={100}
        className="mt-2 h-2 w-full overflow-hidden rounded bg-ink-100 dark:bg-ink-800"
      >
        <div
          className={`h-full ${b.state === 'exceeded' ? 'bg-danger-500' : b.state === 'warn' ? 'bg-warn-500' : 'bg-accent-500'}`}
          style={{ width: `${barWidth(b.percent)}%` }}
        />
      </div>
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-xs">
        <span>
          {t('costs.budgets.spent', {
            spent: formatDecimal(b.spent, 2),
            amount: formatDecimal(b.amount, 2),
            currency: b.currency,
          })}
        </span>
        {b.blocking && <span className="text-danger-600">{t('costs.budgets.blocking')}</span>}
        <Button onClick={() => ask({ kind: 'delete', name: b.name, onConfirm: () => del.mutate() })} disabled={del.isPending}>
          {t('costs.budgets.delete')}
        </Button>
      </div>
    </Card>
    </>
  );
}

function Budgets({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const qc = useQueryClient();
  const budgets = useQuery({ queryKey: ['costs', wsId, 'budgets'], queryFn: () => costsApi.budgets(wsId), retry: false });
  const alerts = useQuery({ queryKey: ['costs', wsId, 'alerts'], queryFn: () => costsApi.alerts(wsId), retry: false });
  const [form, setForm] = useState<BudgetCreate>({
    name: '',
    scope_kind: 'workspace',
    amount: 100,
    warn_pct: 80,
    block_new_jobs: false,
    include_llm: true,
  });
  const create = useMutation({
    mutationFn: () => costsApi.createBudget(wsId, { ...form, scope_id: form.scope_kind === 'workspace' ? null : form.scope_id }),
    onSuccess: () => {
      setForm({ ...form, name: '' });
      qc.invalidateQueries({ queryKey: ['costs', wsId] });
    },
  });
  return (
    <section aria-labelledby="costs-budgets" className="space-y-3">
      <SectionHeader
        id="costs-budgets"
        title={t('costs.budgets.title')}
        description={t('costs.budgets.hint')}
        help={<HelpTip id="workspace.costBudgets" />}
      />
      {budgets.error && <ErrorBanner error={budgets.error} />}
      {budgets.data && budgets.data.length === 0 && (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('costs.budgets.empty')}</p>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        {(budgets.data ?? []).map((b) => (
          <BudgetCard key={b.id} wsId={wsId} b={b} />
        ))}
      </div>
      {budgets.data && (
        <form
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (form.name.trim()) create.mutate();
          }}
        >
          <HelpLabel help="workspace.cstBudgetName" label={<span className="field">{t('costs.budgets.name')}</span>} className="text-xs">
            
            <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </HelpLabel>
          <HelpLabel help="workspace.cstBudgetScope" label={<span className="field">{t('costs.budgets.scope')}</span>} className="text-xs">
            
            <select
              className="input"
              value={form.scope_kind}
              onChange={(e) => setForm({ ...form, scope_kind: e.target.value as BudgetCreate['scope_kind'] })}
            >
              {(['workspace', 'project', 'experiment', 'user'] as const).map((s) => (
                <option key={s} value={s}>
                  {t(`costs.budgets.scopes.${s}`)}
                </option>
              ))}
            </select>
          </HelpLabel>
          {form.scope_kind !== 'workspace' && (
            <HelpLabel help="workspace.cstBudgetScopeId" label={<span className="field">{t('costs.budgets.scopeId')}</span>} className="text-xs">
              
              <input className="input w-72" value={form.scope_id ?? ''} onChange={(e) => setForm({ ...form, scope_id: e.target.value })} />
            </HelpLabel>
          )}
          <HelpLabel help="workspace.cstBudgetAmount" label={<span className="field">{t('costs.budgets.amount')}</span>} className="text-xs">
            
            <input
              className="input w-28"
              type="number"
              min={1}
              step="any"
              value={form.amount}
              onChange={(e) => setForm({ ...form, amount: Number(e.target.value) })}
            />
          </HelpLabel>
          <HelpLabel help="workspace.cstWarnPct" label={<span className="field">{t('costs.budgets.warnPct')}</span>} className="text-xs">
            
            <input
              className="input w-20"
              type="number"
              min={1}
              max={100}
              value={form.warn_pct}
              onChange={(e) => setForm({ ...form, warn_pct: Number(e.target.value) })}
            />
          </HelpLabel>
          <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-1.5 text-xs">
            <input
              type="checkbox"
              checked={!!form.block_new_jobs}
              onChange={(e) => setForm({ ...form, block_new_jobs: e.target.checked })}
            />
            {t('costs.budgets.block')}
          </label><HelpTip id="workspace.costBlock" /></span>
          <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-1.5 text-xs">
            <input
              type="checkbox"
              checked={!!form.include_llm}
              onChange={(e) => setForm({ ...form, include_llm: e.target.checked })}
            />
            {t('costs.budgets.includeLlm')}
          </label><HelpTip id="workspace.cstIncludeLlm" /></span>
          <Button type="submit" variant="primary" disabled={create.isPending || !form.name.trim()}>
            {t('costs.budgets.create')}
          </Button>
          {create.error && <ErrorBanner error={create.error} />}
        </form>
      )}
      {alerts.data && alerts.data.length > 0 && (
        <div>
          <h3 className="h-section">{t('costs.budgets.alerts')}</h3>
          <ul className="mt-1 space-y-0.5 text-sm">
            {alerts.data.slice(0, 8).map((a) => (
              <li key={a.id}>
                {t('costs.budgets.alertLine', {
                  budget: a.budget ?? '',
                  level: t(`costs.budgets.levels.${a.level}`),
                  spent: formatDecimal(a.spent, 2),
                  amount: formatDecimal(a.amount, 2),
                })}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function Idle({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const q = useQuery({ queryKey: ['costs', wsId, 'idle'], queryFn: () => costsApi.idle(wsId), retry: false });
  const d = q.data;
  return (
    <section aria-labelledby="costs-idle" className="space-y-2">
      <SectionHeader
        id="costs-idle"
        title={t('costs.idle.title')}
        description={t('costs.idle.hint')}
        help={<HelpTip id="workspace.costIdle" />}
      />
      {q.error && <ErrorBanner error={q.error} />}
      {d && d.deployments.length === 0 && d.notebooks.length === 0 && (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('costs.idle.empty')}</p>
      )}
      {d && d.deployments.length > 0 && (
        <div>
          <h3 className="h-section">{t('costs.idle.deployments')}</h3>
          <ul className="mt-1 space-y-0.5 text-sm">
            {d.deployments.map((r) => (
              <li key={r.id}>
                <span className="font-mono text-xs">{r.endpoint_slug}</span> · {t('costs.idle.idleDays', { count: Math.floor(r.idle_days) })} ·{' '}
                {t('costs.idle.monthly', { value: formatDecimal(r.monthly_cost, 2), currency: r.currency })}
              </li>
            ))}
          </ul>
        </div>
      )}
      {d && d.notebooks.length > 0 && (
        <div>
          <h3 className="h-section">{t('costs.idle.notebooks')}</h3>
          <ul className="mt-1 space-y-0.5 text-sm">
            {d.notebooks.map((r) => (
              <li key={r.id}>
                {r.name} · {t('costs.idle.idleHours', { count: Math.floor(r.idle_hours) })} ·{' '}
                {t('costs.idle.monthly', { value: formatDecimal(r.monthly_cost, 2), currency: r.currency })}
              </li>
            ))}
          </ul>
        </div>
      )}
      {d && d.potential_monthly_saving > 0 && (
        <p className="text-sm font-medium">
          {t('costs.idle.saving', { value: formatDecimal(d.potential_monthly_saving, 2), currency: 'USD' })}
        </p>
      )}
    </section>
  );
}

export function Costs() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  return (
    <div className="space-y-10">
      <Summary wsId={wsId} />
      <Budgets wsId={wsId} />
      <AgentCostsSection wsId={wsId} />
      <Idle wsId={wsId} />
      <Prices wsId={wsId} />
    </div>
  );
}
