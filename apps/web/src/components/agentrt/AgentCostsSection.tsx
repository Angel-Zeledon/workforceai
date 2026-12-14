/** "AI agents" section of the Costs page: model spend and tokens per agent, with monthly budgets. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { agentShipApi } from '@/api/agentrt';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';
import { ErrorLine, Th } from './shipCommon';
import { inputCls, rowCls, tableCls, theadCls, usd, useShipT } from './shipHelpers';

const DAYS = [7, 30, 90] as const;

export function AgentCostsSection({ wsId }: { wsId: string }) {
  const tt = useShipT();
  const [days, setDays] = useState<number>(30);
  const q = useQuery({
    queryKey: ['agent-costs', wsId, days],
    queryFn: () => agentShipApi.costs(wsId, days),
    enabled: !!wsId,
    retry: false,
  });
  const data = q.data;
  return (
    <section aria-labelledby="costs-agents" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="costs-agents" className="flex items-center gap-1 text-base font-semibold text-ink-900 dark:text-ink-50">
            {tt('costs.title')} <HelpTip id="workspace.agentShipCosts" />
          </h2>
          <p className="hint max-w-3xl">{tt('costs.intro')}</p>
        </div>
        <div className="flex items-center gap-1">
          <label htmlFor="agent-costs-days" className="text-[12.5px] font-medium">
            {tt('costs.days')}
          </label>
          <HelpTip id="workspace.agentShipCostsDays" />
          <select
            id="agent-costs-days"
            className={`${inputCls} w-auto`}
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
          >
            {DAYS.map((d) => (
              <option key={d} value={d}>
                {tt('costs.lastDays', { count: d })}
              </option>
            ))}
          </select>
        </div>
      </div>
      <ErrorLine error={q.error} />
      {data ? <p className="text-[13px] font-medium">{tt('costs.total', { total: usd(data.total_usd) })}</p> : null}
      {data && data.items.length === 0 ? <p className="hint">{tt('costs.empty')}</p> : null}
      {data && data.items.length > 0 ? (
        <div className="overflow-x-auto">
          <table className={tableCls}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentRuntime">{tt('costs.col.agent')}</Th>
                <Th help="workspace.agentShipColRuns" right>
                  {tt('costs.col.runs')}
                </Th>
                <Th help="workspace.agentShipTokens" right>
                  {tt('costs.col.tokensIn')}
                </Th>
                <Th help="workspace.agentShipTokens" right>
                  {tt('costs.col.tokensOut')}
                </Th>
                <Th help="workspace.agentShipColToolCalls" right>
                  {tt('costs.col.toolCalls')}
                </Th>
                <Th help="workspace.agentShipColCost" right>
                  {tt('costs.col.cost')}
                </Th>
                <Th help="workspace.agentShipMonthSpent" right>
                  {tt('costs.col.month')}
                </Th>
                <Th help="workspace.agentShipMonthlyBudget" right>
                  {tt('costs.col.budget')}
                </Th>
                <Th help="workspace.agentShipBudgetUsed" right>
                  {tt('costs.col.used')}
                </Th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((i) => (
                <tr key={i.agent_id} className={rowCls}>
                  <td className="px-2 py-1.5">
                    <Link
                      to={`/workspaces/${wsId}/agents/${i.agent_id}`}
                      className="text-accent-700 underline dark:text-accent-300"
                    >
                      {i.name}
                    </Link>
                    {i.status !== 'active' ? <span className="hint ml-1">({tt('status.archived')})</span> : null}
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(i.runs)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(i.tokens_in)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(i.tokens_out)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(i.tool_calls)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{usd(i.cost_usd)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{usd(i.month_spent_usd)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{i.monthly_budget_usd != null ? usd(i.monthly_budget_usd) : '—'}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">
                    {i.budget_used != null ? (
                      <span className={i.budget_used >= 1 ? 'pill-danger' : i.budget_used >= 0.8 ? 'pill-warn' : ''}>
                        {Math.round(i.budget_used * 100)}%
                      </span>
                    ) : (
                      '—'
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
