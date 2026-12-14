import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { approvalsInboxApi, type ApprovalAction, type ApprovalItem } from '@/api/inbox';
import { Dialog } from '@/components/Dialog';
import { StatusChip } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatRelativeTime } from '@/i18n/format';
import { actionBody, actionLabelKey, dyn, safeLink, severityTone } from './inbox.helpers';

const FIELD =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

/**
 * Every approval waiting in the workspace, whatever its kind, in one list.
 * Deciding calls the route that already owns that kind of decision, so its rules apply unchanged.
 */
export function ApprovalsInbox({ workspaceId }: { workspaceId: string }) {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  const qc = useQueryClient();
  const [kind, setKind] = useState('');
  const [onlyMine, setOnlyMine] = useState(false);
  const [rejecting, setRejecting] = useState<{ item: ApprovalItem; action: ApprovalAction } | null>(null);
  const [reason, setReason] = useState('');

  const list = useQuery({
    queryKey: ['approvals-inbox', workspaceId, kind],
    queryFn: () => approvalsInboxApi.list(workspaceId, kind || undefined),
    enabled: !!workspaceId,
    retry: false,
  });
  const decide = useMutation({
    mutationFn: (v: { action: ApprovalAction; reason?: string }) =>
      approvalsInboxApi.act(v.action, actionBody(v.action, v.reason)),
    onSuccess: () => {
      setRejecting(null);
      setReason('');
      void qc.invalidateQueries({ queryKey: ['approvals-inbox', workspaceId] });
      void qc.invalidateQueries({ queryKey: ['inbox'] });
    },
  });

  const data = list.data;
  const items = (data?.items ?? []).filter((i) => !onlyMine || i.can_decide);

  const run = (item: ApprovalItem, action: ApprovalAction) => {
    if (action.needs_reason) {
      setRejecting({ item, action });
      return;
    }
    decide.mutate({ action });
  };

  return (
    <section aria-label={t('approvals.title')} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="inline-flex items-center gap-1 text-[14px] font-semibold text-ink-900 dark:text-ink-50">
            {t('approvals.title')}
            <HelpTip id="inbox.approvalsInbox" />
          </h2>
          <p className="text-[12px] text-ink-600 dark:text-ink-300">{t('approvals.lead')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex items-center gap-1.5 text-[12px] text-ink-700 dark:text-ink-200">
            <input type="checkbox" checked={onlyMine} onChange={(e) => setOnlyMine(e.target.checked)} />
            {t('approvals.onlyMine')}
          </label>
          <label htmlFor="approvals-kind" className="sr-only">
            {t('approvals.kind')}
          </label>
          <Select
            id="approvals-kind"
            value={kind}
            onChange={setKind}
            options={[
              { value: '', label: t('approvals.allKinds') },
              ...(data?.kinds ?? []).map((k) => ({ value: k, label: t(`approvals.kinds.${k}`, { defaultValue: k }) })),
            ]}
          />
        </div>
      </div>
      {data && data.to_decide > 0 && (
        <p className="text-[12px] font-medium text-accent-700 dark:text-accent-400">
          {t('approvals.toDecide', { count: data.to_decide })}
        </p>
      )}
      {data && data.errors.length > 0 && (
        <p role="status" className="text-[12px] text-warn-700 dark:text-warn-500">
          {t('approvals.partial', { kinds: data.errors.join(', ') })}
        </p>
      )}
      {list.isError ? (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {t('approvals.error')}
        </p>
      ) : list.isLoading ? null : items.length === 0 ? (
        <p className="text-[13px] text-ink-500">{t('approvals.empty')}</p>
      ) : (
        <ul className="space-y-2" data-testid="approvals-list">
          {items.map((it) => {
            const href = safeLink(it.link);
            return (
              <li key={it.id} className="rounded-lg border border-ink-100 px-3 py-2.5 dark:border-ink-800">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusChip tone="accent">{t(`approvals.kinds.${it.kind}`, { defaultValue: it.kind })}</StatusChip>
                      {it.severity !== 'info' && (
                        <StatusChip tone={severityTone(it.severity)}>{t(`severity.${it.severity}`)}</StatusChip>
                      )}
                      <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{it.title}</span>
                    </div>
                    {it.detail && <p className="mt-0.5 text-[12px] text-ink-600 dark:text-ink-300">{it.detail}</p>}
                    <p className="mt-0.5 text-[11px] text-ink-500 dark:text-ink-400">
                      {[
                        it.requested_by ? t('approvals.requestedBy', { name: it.requested_by.name }) : '',
                        formatRelativeTime(it.requested_at),
                        it.mine ? t('approvals.yours') : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    {href && (
                      <Link to={href} className="text-[12px] text-accent-700 hover:underline dark:text-accent-400">
                        {t('approvals.open')}
                      </Link>
                    )}
                    {it.can_decide ? (
                      it.actions.map((a) => (
                        <Button
                          key={a.action}
                          variant={a.action === 'approve' ? 'primary' : 'secondary'}
                          disabled={decide.isPending}
                          onClick={() => run(it, a)}
                        >
                          {t(actionLabelKey(it.kind, a.action))}
                        </Button>
                      ))
                    ) : (
                      <span className="text-[12px] text-ink-500">{t('approvals.cannotDecide')}</span>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {decide.isError && (
        <p role="alert" className="text-[13px] text-danger-700 dark:text-danger-500">
          {errorMessage(decide.error)}
        </p>
      )}
      <Dialog
        open={rejecting !== null}
        onClose={() => setRejecting(null)}
        title={t('approvals.reasonTitle')}
        footer={
          <div className="flex justify-end gap-2">
            <Button onClick={() => setRejecting(null)}>{t('approvals.cancel')}</Button>
            <Button
              variant="primary"
              disabled={decide.isPending || reason.trim().length < 3}
              onClick={() => rejecting && decide.mutate({ action: rejecting.action, reason })}
            >
              {t('approvals.confirmReject')}
            </Button>
          </div>
        }
      >
        <label htmlFor="approval-reason" className="mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300">
          {t('approvals.reasonLabel')}
        </label>
        <textarea
          id="approval-reason"
          className={FIELD}
          rows={3}
          maxLength={500}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
        <p className="mt-1 text-[11px] text-ink-500">{t('approvals.reasonHint')}</p>
      </Dialog>
    </section>
  );
}
