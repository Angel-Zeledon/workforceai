/** Runs of one agent: a table with a drawer that reuses the step trace. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { agentApi, type AgentRun } from '@/api/agentrt';
import { Dialog } from '@/components/Dialog';
import { formatDateTime, formatInteger } from '@/i18n/format';
import { RunTrace } from './RunTrace';
import { ErrorLine, StatusText, Th } from './shipCommon';
import { rowCls, tableCls, theadCls, usd, useShipT } from './shipHelpers';

function triggerKind(r: AgentRun): string {
  const k = r.trigger && typeof r.trigger.kind === 'string' ? r.trigger.kind : 'manual';
  if (r.eval_run_id) return 'evaluation';
  return k;
}

export function RunsTab({ wsId, agentId, canWrite }: { wsId: string; agentId: string; canWrite: boolean }) {
  const tt = useShipT();
  const [open, setOpen] = useState<string | null>(null);
  const runs = useQuery({
    queryKey: ['agent-runs', wsId, agentId, 'all'],
    queryFn: () => agentApi.runsOf(wsId, agentId),
    refetchInterval: 5000,
  });
  const rows = runs.data ?? [];
  return (
    <div className="space-y-3">
      <ErrorLine error={runs.error} />
      {!runs.isLoading && rows.length === 0 ? <p className="hint">{tt('runs.empty')}</p> : null}
      {rows.length > 0 ? (
        <div className="overflow-x-auto">
          <table className={tableCls}>
            <thead className={theadCls}>
              <tr>
                <Th help="workspace.agentShipColCreated">{tt('runs.col.created')}</Th>
                <Th help="workspace.agentVersion">{tt('runs.col.version')}</Th>
                <Th help="workspace.agentShipColTrigger">{tt('runs.col.trigger')}</Th>
                <Th help="workspace.agentShipColStatus">{tt('runs.col.status')}</Th>
                <Th help="workspace.agentRunSteps" right>
                  {tt('runs.col.steps')}
                </Th>
                <Th help="workspace.agentShipColToolCalls" right>
                  {tt('runs.col.toolCalls')}
                </Th>
                <Th help="workspace.agentShipTokens" right>
                  {tt('runs.col.tokens')}
                </Th>
                <Th help="workspace.agentShipColCost" right>
                  {tt('runs.col.cost')}
                </Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id} className={rowCls}>
                  <td className="px-2 py-1.5">
                    <button type="button" className="text-accent-700 underline dark:text-accent-300" onClick={() => setOpen(r.id)}>
                      {formatDateTime(r.created_at)}
                    </button>
                  </td>
                  <td className="px-2 py-1.5">{tt('common.versionN', { version: r.version })}</td>
                  <td className="px-2 py-1.5">{tt(`runs.trigger.${triggerKind(r)}`, { defaultValue: triggerKind(r) })}</td>
                  <td className="px-2 py-1.5">
                    <StatusText status={r.status} />
                  </td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(r.steps)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(r.tool_calls)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{formatInteger(r.tokens_in + r.tokens_out)}</td>
                  <td className="px-2 py-1.5 text-right tabular-nums">{usd(r.cost_micro / 1e6)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <Dialog open={!!open} onClose={() => setOpen(null)} title={tt('runs.detail')} size="xl">
        {open ? <RunTrace key={open} wsId={wsId} runId={open} canWrite={canWrite} /> : null}
      </Dialog>
    </div>
  );
}
