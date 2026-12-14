/** Where the gateway money goes: spend by day, endpoint and model, and what the cache and routing saved. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { PlotlyFigure } from '@/components/PlotlyFigure';
import { errorMessage } from '@/api/client';
import { llmOptimizerApi } from '@/api/llmOptimizer';
import type { CostRow } from '@/api/llmOptimizer';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

const usd = (micro: number) => `$${(micro / 1_000_000).toFixed(micro < 10_000_000 ? 4 : 2)}`;

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="card-tight">
      <dt className="text-xs text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="mt-0.5 text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function Table({ title, rows }: { title: string; rows: { name: string; row: CostRow }[] }) {
  const { t } = useTranslation('llm');
  return (
    <section className="space-y-2" aria-label={title}>
      <h3 className="text-sm font-semibold">{title}</h3>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="text-ink-500">
              <th className="px-3 py-1.5">{title}</th>
              <th className="px-3 py-1.5 text-right">{t('costs.calls')}</th>
              <th className="px-3 py-1.5 text-right">{t('costs.cost')}</th>
              <th className="px-3 py-1.5 text-right">{t('costs.cacheHits')}</th>
              <th className="px-3 py-1.5 text-right">{t('costs.routed')}</th>
              <th className="px-3 py-1.5 text-right">{t('costs.fallbacks')}</th>
              <th className="px-3 py-1.5 text-right">{t('costs.saved')}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ name, row }) => (
              <tr key={name} className="border-t border-ink-200 dark:border-ink-700">
                <td className="px-3 py-1.5 font-mono" data-i18n-ignore>
                  {name}
                </td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatInteger(row.calls)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{usd(row.cost_micro)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatInteger(row.cache_hits)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatInteger(row.routed)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{formatInteger(row.fallbacks)}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{usd(row.saved_micro)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function CostsPanel({ wsId }: { wsId: string }) {
  const { t } = useTranslation('llm');
  const [days, setDays] = useState(30);
  const q = useQuery({ queryKey: ['llm-costs', wsId, days], queryFn: () => llmOptimizerApi.costs(wsId, days) });
  if (q.isError) {
    return (
      <p role="alert" className="error">
        {errorMessage(q.error)}
      </p>
    );
  }
  const d = q.data;
  const figure = d
    ? {
        data: [
          { type: 'bar', name: t('costs.cost'), x: d.daily.map((x) => x.day), y: d.daily.map((x) => x.cost_micro / 1_000_000) },
          { type: 'bar', name: t('costs.saved'), x: d.daily.map((x) => x.day), y: d.daily.map((x) => x.saved_micro / 1_000_000) },
        ],
        layout: { barmode: 'group', title: { text: t('costs.chartTitle') }, height: 280 },
      }
    : null;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">{t('costs.title')}</h2>
        <HelpTip id="workspace.llmCosts" />
        <label className="ml-auto flex items-center gap-2 text-xs">
          {t('costs.period')}
          <select className="input w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label={t('costs.period')}>
            {[7, 30, 90].map((n) => (
              <option key={n} value={n}>
                {t('costs.days', { count: n })}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="hint max-w-3xl">{t('costs.intro')}</p>
      {d && (
        <>
          <dl className="grid grid-cols-2 gap-3 lg:grid-cols-6">
            <Stat label={t('costs.spend')} value={usd(d.totals.cost_micro)} />
            <Stat label={t('costs.saved')} value={usd(d.totals.saved_micro)} />
            <Stat label={t('costs.without')} value={usd(d.totals.spend_without_optimizer_micro)} />
            <Stat label={t('costs.hitRate')} value={`${(d.totals.cache_hit_rate * 100).toFixed(1)}%`} />
            <Stat label={t('costs.routed')} value={formatInteger(d.totals.routed)} />
            <Stat label={t('costs.fallbackRate')} value={`${(d.totals.fallback_rate * 100).toFixed(1)}%`} />
          </dl>
          <PlotlyFigure figure={figure} loading={q.isLoading} ariaLabel={t('costs.chartTitle')} hideToolbar height={280} />
          <Table title={t('costs.byEndpoint')} rows={d.by_endpoint.map((r) => ({ name: r.endpoint, row: r }))} />
          <Table title={t('costs.byModel')} rows={d.by_model.map((r) => ({ name: r.model, row: r }))} />
          {d.budgets.length > 0 && (
            <section className="space-y-2" aria-label={t('costs.budgets')}>
              <h3 className="text-sm font-semibold">{t('costs.budgets')}</h3>
              <ul className="space-y-1 text-sm">
                {d.budgets.map((b) => (
                  <li key={b.endpoint_id} className="flex items-center gap-3">
                    <span className="w-48 truncate font-mono" data-i18n-ignore>
                      {b.endpoint}
                    </span>
                    <progress className="h-2 w-48" max={b.budget_micro} value={Math.min(b.spent_micro, b.budget_micro)} aria-label={b.endpoint} />
                    <span className="tabular-nums">{t('costs.budgetLine', { spent: usd(b.spent_micro), budget: usd(b.budget_micro) })}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}
