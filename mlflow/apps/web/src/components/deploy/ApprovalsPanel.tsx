/**
 * Model approvals: the history of one endpoint ("Approvals" tab) and the
 * inbox of requests waiting for the signed-in approver (Deployments page).
 */

import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { CircleAlert, ShieldCheck } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { approvalsApi } from '@/api/endpoints';
import type { ModelApproval, ModelApprovalState } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { formatDateTime } from '@/i18n/format';

const STATE_TONE: Record<ModelApprovalState, ChipTone> = {
  pending: 'warn',
  approved: 'success',
  rejected: 'danger',
  cancelled: 'neutral',
};
const AREA =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

function useRefresh() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ['approvals'] });
    void qc.invalidateQueries({ queryKey: ['deployments'] });
    void qc.invalidateQueries({ queryKey: ['challengers'] });
  };
}

function DecisionDialog({
  approval,
  verb,
  onClose,
}: {
  approval: ModelApproval;
  verb: 'approve' | 'reject';
  onClose: () => void;
}) {
  const { t } = useTranslation('deploy');
  const refresh = useRefresh();
  const [reason, setReason] = useState('');
  const reject = verb === 'reject';
  const decide = useMutation({
    mutationFn: () =>
      reject
        ? approvalsApi.reject(approval.id, reason.trim())
        : approvalsApi.approve(approval.id, reason.trim() || undefined),
    onSuccess: () => {
      refresh();
      onClose();
    },
  });
  const id = `appr-reason-${approval.id}`;
  return (
    <Dialog
      open
      onClose={onClose}
      title={t(reject ? 'approvals.rejectTitle' : 'approvals.approveTitle')}
      description={reject ? t('approvals.rejectHint') : t('approvals.approveBody')}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button
            variant="primary"
            disabled={decide.isPending || (reject && reason.trim().length < 3)}
            onClick={() => decide.mutate()}
          >
            {t(reject ? 'approvals.reject' : 'approvals.approve')}
          </Button>
        </>
      }
    >
      <div className="space-y-1">
        <label htmlFor={id} className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
          {t(reject ? 'approvals.reasonLabel' : 'approvals.reasonOptional')}
        </label>
        <textarea
          id={id}
          rows={3}
          maxLength={500}
          className={AREA}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        {decide.error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(decide.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}

export function ApprovalRow({ approval, showLink }: { approval: ModelApproval; showLink?: boolean }) {
  const { t } = useTranslation('deploy');
  const [deciding, setDeciding] = useState<'approve' | 'reject' | null>(null);
  const a = approval;
  return (
    <li className="space-y-1.5 px-3.5 py-3" data-testid="approval-row">
      <div className="flex flex-wrap items-center gap-2">
        <StatusChip tone={STATE_TONE[a.state]}>{t(`approvals.state.${a.state}`)}</StatusChip>
        <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">
          {t(`approvals.kind.${a.kind}`)}
        </span>
        {a.model_label && <span className="font-mono text-[12.5px] text-ink-600 dark:text-ink-300">{a.model_label}</span>}
        <span className="ml-auto text-[12px] text-ink-500">{formatDateTime(a.created_at)}</span>
      </div>
      <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
        {a.requested_by ? t('approvals.requestedBy', { name: a.requested_by.name }) : ''}
        {a.request_note ? ` · ${t('approvals.note', { note: a.request_note })}` : ''}
      </p>
      {a.decided_by && (
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
          {t('approvals.decidedBy', { name: a.decided_by.name })}
          {a.decision_reason ? ` · ${t('approvals.reason', { reason: a.decision_reason })}` : ''}
        </p>
      )}
      {a.state === 'pending' && (
        <div className="flex flex-wrap items-center gap-2 pt-0.5">
          {a.can_decide ? (
            <>
              <Button variant="primary" onClick={() => setDeciding('approve')}>
                {t('approvals.approve')}
              </Button>
              <Button onClick={() => setDeciding('reject')}>{t('approvals.reject')}</Button>
            </>
          ) : (
            <span className="text-[12.5px] text-ink-500">{t('approvals.otherApprover')}</span>
          )}
          {showLink && (
            <Link
              to={`/deployments/${a.deployment_id}?tab=approvals`}
              className="text-[13px] text-accent-600 hover:underline dark:text-accent-400"
            >
              {t('approvals.open')}
            </Link>
          )}
        </div>
      )}
      {deciding && <DecisionDialog approval={a} verb={deciding} onClose={() => setDeciding(null)} />}
    </li>
  );
}

export function ApprovalsPanel({
  deploymentId,
  status,
  canWrite,
}: {
  deploymentId: string;
  status: string;
  canWrite: boolean;
}) {
  const { t } = useTranslation('deploy');
  const refresh = useRefresh();
  const [note, setNote] = useState('');
  const list = useQuery({
    queryKey: ['approvals', 'deployment', deploymentId],
    queryFn: () => approvalsApi.listDeployment(deploymentId),
  });
  const again = useMutation({
    mutationFn: () => approvalsApi.requestAgain(deploymentId, note.trim() || undefined),
    onSuccess: () => {
      setNote('');
      refresh();
    },
  });
  if (list.isError) {
    return (
      <RetryErrorCard
        title={t('approvals.loadError')}
        error={list.error}
        onRetry={() => void list.refetch()}
      />
    );
  }
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">
        <WithHelp id="deploy.approval">{t('approvals.intro')}</WithHelp>
      </p>
      {status === 'pending_approval' && (
        <p role="status" className="flex items-start gap-2 text-[13px] text-warn-700 dark:text-warn-500">
          <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {t('approvals.pendingBanner')}
        </p>
      )}
      {status === 'rejected' && (
        <div className="space-y-2">
          <p role="status" className="flex items-start gap-2 text-[13px] text-danger-700 dark:text-danger-500">
            <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
            {t('approvals.rejectedBanner')}
          </p>
          {canWrite && (
            <div className="max-w-xl space-y-1.5">
              <div className="flex items-center gap-1">
                <label htmlFor="appr-note" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
                {t('approvals.resubmitNote')}
              </label>
                <HelpTip id="deploy.approval" />
              </div>
              <textarea
                id="appr-note"
                rows={2}
                maxLength={500}
                className={AREA}
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
              <Button variant="primary" disabled={again.isPending} onClick={() => again.mutate()}>
                {t('approvals.resubmit')}
              </Button>
              {again.error && (
                <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                  {errorMessage(again.error)}
                </p>
              )}
            </div>
          )}
        </div>
      )}
      <Card
        header={
          <>
            <ShieldCheck className="h-4 w-4 text-ink-500" aria-hidden />
            <span>{t('approvals.title')}</span>
          </>
        }
        className="overflow-hidden"
      >
        {!list.data ? (
          <p className="text-[13px] text-ink-500">…</p>
        ) : list.data.length === 0 ? (
          <p className="text-[13px] text-ink-500">{t('approvals.empty')}</p>
        ) : (
          <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
            {list.data.map((a) => (
              <ApprovalRow key={a.id} approval={a} />
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

/** Requests waiting for a decision in the workspace (hidden when there are none). */
export function PendingApprovalsCard({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation('deploy');
  const list = useQuery({
    queryKey: ['approvals', 'workspace', workspaceId, 'pending'],
    queryFn: () => approvalsApi.listWorkspace(workspaceId, 'pending'),
    retry: false,
  });
  const items = list.data ?? [];
  if (items.length === 0) return null;
  return (
    <Card
      header={
        <>
          <ShieldCheck className="h-4 w-4 text-warn-700 dark:text-warn-500" aria-hidden />
          <span>{t('approvals.inboxTitle')}</span>
          <span className="text-[12.5px] font-normal text-ink-500">
            {t('approvals.inboxCount', { count: items.length })}
          </span>
        </>
      }
      className="overflow-hidden"
    >
      <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
        {items.map((a) => (
          <ApprovalRow key={a.id} approval={a} showLink />
        ))}
      </ul>
    </Card>
  );
}
