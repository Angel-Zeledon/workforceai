/** Monthly spend cap of the agent (USD), what it spent this month, and a link to the Costs page. */
import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { readNumber } from '@/lib/numberText';
import { agentApi, type Agent } from '@/api/agentrt';
import { ErrorLine, Field } from './shipCommon';
import { inputCls, usd, useShipT } from './shipHelpers';

export function BudgetTab({ wsId, agent, canWrite }: { wsId: string; agent: Agent; canWrite: boolean }) {
  const tt = useShipT();
  const qc = useQueryClient();
  const [value, setValue] = useState(agent.monthly_budget_usd != null ? String(agent.monthly_budget_usd) : '');
  const save = useMutation({
    mutationFn: async () => {
      const amount = readNumber(value, tt('budget.label')) ?? 0;
      // The server reads 0 as "no budget": a negative amount must not remove the limit.
      if (amount < 0) throw new Error(tt('budget.negative'));
      return agentApi.patch(wsId, agent.id, { monthly_budget_usd: amount });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agent', wsId, agent.id] });
      qc.invalidateQueries({ queryKey: ['agents', wsId] });
    },
  });
  const budget = agent.monthly_budget_usd ?? null;
  const spent = agent.month_spent_usd ?? 0;
  const pct = budget ? Math.min(100, Math.round((spent / budget) * 100)) : 0;
  return (
    <div className="max-w-xl space-y-4">
      <p className="hint">{tt('budget.intro')}</p>
      <dl className="grid grid-cols-2 gap-y-1 text-[13px]">
        <dt className="hint">{tt('budget.spent')}</dt>
        <dd className="font-medium">{usd(spent)}</dd>
        <dt className="hint">{tt('budget.current')}</dt>
        <dd className="font-medium">{budget != null ? usd(budget) : tt('budget.none')}</dd>
      </dl>
      {budget ? (
        <div
          role="meter"
          aria-label={tt('budget.used')}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
        >
          <div
            className={`h-full rounded-full ${pct >= 100 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-accent-600'}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      ) : null}
      {canWrite ? (
        <div className="space-y-2">
          <Field label={tt('budget.label')} htmlFor="agent-budget" help="workspace.agentShipMonthlyBudget" hint={tt('budget.hint')}>
            <input
              id="agent-budget"
              inputMode="decimal"
              className={inputCls}
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
          </Field>
          <button type="button" className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>
            {tt('common.save')}
          </button>
          <ErrorLine error={save.error} />
        </div>
      ) : null}
      <Link to={`/workspaces/${wsId}/costs`} className="text-[13px] text-accent-700 underline dark:text-accent-300">
        {tt('budget.costsLink')}
      </Link>
    </div>
  );
}
