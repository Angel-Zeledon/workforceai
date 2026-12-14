/**
 * Approvals inbox (Models > Approvals tab) — Phase 12 governance.
 *
 * Two-column layout: pending list on the left, detail pane on the
 * right (signature progress bar, request payload, action buttons).
 * Approving / rejecting / executing fires the matching governanceApi
 * call and refreshes the list.
 */

import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { governanceApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Dialog } from '@/components/Dialog';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import type { ApprovalStatus, ApprovalWorkflow } from '@/api/types';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';

const STATUS_PILL: Record<ApprovalStatus, string> = {
  pending: 'pill-accent',
  approved: 'pill-success',
  rejected: 'pill bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300',
  executed: 'pill-success',
  cancelled: 'pill-neutral',
};

const STATUS_KEY = {
  pending: 'approvals.status.pending',
  approved: 'approvals.status.approved',
  executed: 'approvals.status.executed',
  rejected: 'approvals.status.rejected',
  cancelled: 'approvals.status.cancelled',
} as const satisfies Record<ApprovalStatus, string>;

/** Approvals inbox body (no page header): the Models > Approvals tab. */
export function ApprovalsPanel() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  const [filter, setFilter] = useState<ApprovalStatus | ''>('pending');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [comment, setComment] = useState('');
  // Signing, rejecting and executing are writes: read-only roles only browse.
  const { canWrite, isAdmin } = useWorkspaceAccess(wsId);

  const list = useQuery({
    queryKey: ['approvals', wsId, filter || 'all'],
    queryFn: () => governanceApi.list(wsId, filter || undefined),
    enabled: !!wsId,
  });

  const selected = useMemo(
    () => list.data?.find((a) => a.id === selectedId) ?? null,
    [list.data, selectedId],
  );

  // Rejecting and executing ask first (they are not undoable).
  const [confirming, setConfirming] = useState<'reject' | 'execute' | null>(null);

  const onSettled = () => {
    qc.invalidateQueries({ queryKey: ['approvals', wsId] });
    // Executing a promotion changes the registry: refresh it too.
    qc.invalidateQueries({ queryKey: ['registered-models'] });
    setComment('');
  };

  const approve = useMutation({
    mutationFn: (id: string) => governanceApi.approve(id, { comment: comment || undefined }),
    onSettled,
  });
  const reject = useMutation({
    mutationFn: (id: string) => governanceApi.reject(id, { comment: comment || undefined }),
    onSettled,
  });
  const exec = useMutation({
    mutationFn: (id: string) => governanceApi.execute(id),
    onSettled,
  });
  const actionError = approve.error ?? reject.error ?? exec.error;
  const resetErrors = () => {
    approve.reset();
    reject.reset();
    exec.reset();
  };

  const [pageRaw, setPage] = useState(0);
  const page = clampPage(pageRaw, list.data?.length ?? 0);

  return (
    <div className="space-y-6">
      <p className="text-sm text-ink-500">{t('approvals.subtitle')}</p>

      <div className="flex flex-wrap gap-2">
        {(['pending', 'approved', 'executed', 'rejected', 'cancelled', ''] as const).map(
          (f) => (
            <button
              key={f || 'all'}
              type="button"
              onClick={() => {
                setFilter(f);
                setPage(0);
              }}
              className={`pill ${
                filter === f
                  ? 'bg-accent-500 text-white'
                  : 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-300'
              }`}
            >
              {f ? t(STATUS_KEY[f]) : t('approvals.status.all')}
            </button>
          ),
        )}
      </div>

      <div className="grid grid-cols-1 items-start gap-6 md:grid-cols-2 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <section>
          <h2 className="h-section mb-3">
            <WithHelp id="runs.approvals">{t('approvals.requests', { count: list.data?.length ?? 0 })}</WithHelp>
          </h2>
          {list.isLoading && (
            <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
          )}
          {list.isError && (
            <div className="card space-y-3" role="alert">
              <p className="text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(list.error)}
              </p>
              <Button onClick={() => void list.refetch()}>
                {t('actions.retry', { ns: 'common' })}
              </Button>
            </div>
          )}
          {list.data && list.data.length === 0 && (
            <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
              <p className="text-sm text-ink-500">{t('approvals.empty')}</p>
            </div>
          )}
          {list.data && list.data.length > 0 && (
            <ul className="space-y-2">
              {paginate(list.data, page).map((a) => (
                <ApprovalRow
                  key={a.id}
                  approval={a}
                  active={a.id === selectedId}
                  onClick={() => {
                    resetErrors();
                    setSelectedId(a.id);
                  }}
                />
              ))}
            </ul>
          )}
          <Pagination page={page} total={list.data?.length ?? 0} onPage={setPage} />
        </section>

        <section className="space-y-3">
          {actionError && (
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {t('approvals.actionFailed', { message: errorMessage(actionError) })}
            </p>
          )}
          {selected ? (
            <ApprovalDetail
              approval={selected}
              comment={comment}
              setComment={setComment}
              onApprove={() => {
                resetErrors();
                approve.mutate(selected.id);
              }}
              onReject={() => setConfirming('reject')}
              onExecute={() => setConfirming('execute')}
              isPending={approve.isPending || reject.isPending || exec.isPending}
              canWrite={canWrite}
              isAdmin={isAdmin}
            />
          ) : (
            <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center">
              <p className="text-sm text-ink-500">{t('approvals.pickRequest')}</p>
            </div>
          )}
        </section>
      </div>

      {confirming && selected && (
        <Dialog
          open
          onClose={() => setConfirming(null)}
          size="sm"
          title={t(confirming === 'reject' ? 'approvals.rejectTitle' : 'approvals.executeTitle')}
        >
          <div className="space-y-4">
            <p className="text-sm text-ink-700 dark:text-ink-300">
              {confirming === 'reject'
                ? t('approvals.rejectBody')
                : t('approvals.executeBody', {
                    action: t(`approvals.actions.${selected.action}`, {
                      defaultValue: selected.action,
                    }),
                  })}
            </p>
            <div className="flex items-center justify-end gap-2">
              <button type="button" className="btn-secondary" onClick={() => setConfirming(null)}>
                {t('actions.cancel', { ns: 'common' })}
              </button>
              <button
                type="button"
                className={confirming === 'reject' ? 'btn-danger' : 'btn-primary'}
                onClick={() => {
                  resetErrors();
                  if (confirming === 'reject') reject.mutate(selected.id);
                  else exec.mutate(selected.id);
                  setConfirming(null);
                }}
              >
                {t(confirming === 'reject' ? 'approvals.reject' : 'approvals.execute')}
              </button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}

function ApprovalRow({
  approval,
  active,
  onClick,
}: {
  approval: ApprovalWorkflow;
  active: boolean;
  onClick: () => void;
}) {
  const { t } = useTranslation('automation');
  return (
    <li>
      <button
        type="button"
        onClick={onClick}
        className={`w-full text-left card p-4 transition-colors ${
          active
            ? 'ring-2 ring-accent-500'
            : 'hover:bg-ink-50 dark:hover:bg-ink-950/40'
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="font-medium">
            {t(`approvals.actions.${approval.action}`, { defaultValue: approval.action })}
          </span>
          <span className={STATUS_PILL[approval.status]}>
            {STATUS_KEY[approval.status] ? t(STATUS_KEY[approval.status]) : approval.status}
          </span>
        </div>
        <p className="text-xs text-ink-500 mt-1">
          {t(`approvals.targetKinds.${approval.target_kind}`, {
            defaultValue: approval.target_kind,
          })}
        </p>
        <p className="text-xs text-ink-500 mt-1">
          {t('approvals.signatureCount', {
            done: (approval.approvals ?? []).length,
            required: approval.required_approvals,
          })}
        </p>
      </button>
    </li>
  );
}

function ApprovalDetail({
  approval,
  comment,
  setComment,
  onApprove,
  onReject,
  onExecute,
  isPending,
  canWrite,
  isAdmin,
}: {
  approval: ApprovalWorkflow;
  comment: string;
  setComment: (v: string) => void;
  onApprove: () => void;
  onReject: () => void;
  onExecute: () => void;
  isPending: boolean;
  canWrite: boolean;
  isAdmin: boolean;
}) {
  const { t } = useTranslation('automation');
  const sigs = approval.approvals ?? [];
  const isPromotion =
    approval.target_kind === 'registered_model_version' &&
    approval.action === 'promote_to_production';
  return (
    <div className="card space-y-4">
      <header>
        <h3 className="text-base font-semibold">
          {t(`approvals.actions.${approval.action}`, { defaultValue: approval.action })}
        </h3>
        <p className="text-xs text-ink-500 mt-1">
          {t('approvals.target')}{' '}
          {t(`approvals.targetKinds.${approval.target_kind}`, {
            defaultValue: approval.target_kind,
          })}
        </p>
      </header>

      <div>
        <p className="text-xs text-ink-500 mb-1">{t('approvals.signaturesTitle')}</p>
        <div className="space-y-1">
          {sigs.length === 0 && (
            <p className="text-sm text-ink-500 dark:text-ink-400">{t('approvals.noSignatures')}</p>
          )}
          {sigs.map((s, i) => (
            <div
              key={i}
              className="text-xs text-ink-600 dark:text-ink-300 border-l-2 border-accent-500 pl-2"
            >
              {t('approvals.signer', { n: i + 1 })} · {s.approved_at ? t('approvals.signatureApproved') : t('approvals.signatureRejected')}
              {s.comment ? ` — ${s.comment}` : ''}
            </div>
          ))}
        </div>
      </div>

      {approval.request_payload && (
        <details>
          <summary className="text-xs text-ink-500 cursor-pointer">
            {t('approvals.requestPayload')}
          </summary>
          <pre className="mt-2 text-xs bg-ink-50 dark:bg-ink-950 p-2 rounded" data-i18n-ignore>
            {JSON.stringify(approval.request_payload, null, 2)}
          </pre>
        </details>
      )}

      {approval.status === 'pending' && canWrite && (
        // A promotion to production is signed by a workspace admin only.
        <div className="space-y-2">
          <div className="flex items-center gap-1 text-[12px] text-ink-500 dark:text-ink-400">
            {t('approvals.commentAria')}
            <HelpTip id="deploy.apprComment" />
          </div>
          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder={t('approvals.commentPlaceholder')}
            aria-label={t('approvals.commentAria')}
            className="input w-full"
            rows={2}
          />
          <div className="flex gap-2">
            {(isAdmin || !isPromotion) && (
              <button
                type="button"
                onClick={onApprove}
                disabled={isPending}
                className="btn-primary"
              >
                {t('approvals.approve')}
              </button>
            )}
            <button
              type="button"
              onClick={onReject}
              disabled={isPending}
              className="btn-secondary"
            >
              {t('approvals.reject')}
            </button>
          </div>
        </div>
      )}
      {approval.status === 'approved' && canWrite && (
        <button
          type="button"
          onClick={onExecute}
          disabled={isPending}
          className="btn-primary"
        >
          {t('approvals.execute')}
        </button>
      )}
    </div>
  );
}
