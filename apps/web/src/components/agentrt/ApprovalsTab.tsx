/** Pending approvals of one agent: what it asked to do, and approve / reject for those who may decide. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { agentApi } from '@/api/agentrt';
import { formatRelativeTime } from '@/i18n/format';
import { HelpTip } from '@/components/ui/HelpTip';
import { ErrorLine, Pre, RiskPill } from './shipCommon';
import { inputCls, prettyJson, useShipT } from './shipHelpers';

export function ApprovalsTab({ wsId, agentId, canWrite }: { wsId: string; agentId: string; canWrite: boolean }) {
  const tt = useShipT();
  const qc = useQueryClient();
  const [reason, setReason] = useState<Record<string, string>>({});
  const list = useQuery({
    queryKey: ['agent-approvals', wsId],
    queryFn: () => agentApi.approvals(wsId),
    refetchInterval: 5000,
  });
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => agentApi.decide(wsId, id, approve, reason[id]),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['agent-approvals', wsId] });
      qc.invalidateQueries({ queryKey: ['agent-runs', wsId] });
    },
  });
  const items = (list.data ?? []).filter((a) => a.agent_id === agentId);
  return (
    <div className="space-y-3">
      <div className="flex items-start gap-1">
        <p className="hint max-w-3xl">{tt('approvals.intro')}</p>
        <HelpTip id="workspace.agentApproval" />
      </div>
      <ErrorLine error={list.error} />
      {!list.isLoading && items.length === 0 ? <p className="hint">{tt('approvals.empty')}</p> : null}
      <ul className="space-y-3">
        {items.map((ap) => (
          <li key={ap.id} className="rounded-md border border-ink-200 p-3 text-[13px] dark:border-ink-700">
            <div className="flex flex-wrap items-center gap-2">
              <code>{ap.tool}</code>
              <RiskPill risk={ap.risk} />
              <HelpTip id="workspace.agentRisk" />
              <span className="hint ml-auto">{formatRelativeTime(ap.created_at)}</span>
            </div>
            {ap.summary ? (
              <p className="mt-1">
                <span className="font-medium">{tt('approvals.why')}: </span>
                {ap.summary}
              </p>
            ) : null}
            <p className="mt-2 flex items-center gap-1 text-[12px] font-medium">
              {tt('approvals.arguments')} <HelpTip id="workspace.agentShipApprovalArgs" />
            </p>
            <Pre>{prettyJson(ap.arguments)}</Pre>
            {canWrite && ap.can_decide ? (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <input
                  className={`${inputCls} max-w-xs`}
                  aria-label={tt('approvals.reason')}
                  placeholder={tt('approvals.reason')}
                  maxLength={500}
                  value={reason[ap.id] ?? ''}
                  onChange={(e) => setReason((r) => ({ ...r, [ap.id]: e.target.value }))}
                />
                <button
                  type="button"
                  className="btn-primary"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate({ id: ap.id, approve: true })}
                >
                  {tt('approvals.approve')}
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate({ id: ap.id, approve: false })}
                >
                  {tt('approvals.reject')}
                </button>
              </div>
            ) : (
              <p className="hint mt-2">{tt('approvals.notYours')}</p>
            )}
          </li>
        ))}
      </ul>
      <ErrorLine error={decide.error} />
    </div>
  );
}
