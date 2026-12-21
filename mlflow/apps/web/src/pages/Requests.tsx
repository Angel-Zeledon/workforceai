/**
 * /workspaces/:wsId/requests: requests to the data-science team.
 *
 * A list with filters on the left, the selected request (facts, brief, links, conversation and the
 * actions the caller may take) on the right. `?request=<id>` selects one, so a notification can
 * link straight to it.
 */
import { useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { MessageSquarePlus } from 'lucide-react';
import { useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { requestsApi, REQUEST_STATUSES, type DataRequest, type RequestStatus } from '@/api/requests';
import { NewRequestDialog } from '@/components/requests/NewRequestDialog';
import { RequestDetail, type RequestDraft } from '@/components/requests/RequestDetail';
import { PriorityPill, RequestStatusPill } from '@/components/requests/requestUi';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDate } from '@/i18n/format';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

type Mine = 'any' | 'asked' | 'assigned';

export function Requests() {
  const { t } = useTranslation('requests');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [params, setParams] = useSearchParams();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [status, setStatus] = useState<RequestStatus | ''>('');
  const [mine, setMine] = useState<Mine>('any');
  const [q, setQ] = useState('');
  const [creating, setCreating] = useState(false);
  const selected = params.get('request') ?? '';

  const list = useQuery({
    queryKey: ['requests', wsId, status, mine, q],
    queryFn: () => requestsApi.list(wsId, { status: status || undefined, mine, q: q.trim() || undefined }),
    enabled: !!wsId,
  });
  const select = (id: string) => {
    const next = new URLSearchParams(params);
    if (id) next.set('request', id);
    else next.delete('request');
    setParams(next, { replace: true });
  };

  const counts = list.data?.counts;
  const usage = list.data?.usage;
  const statusOptions = [
    { value: '', label: t('filters.all') },
    ...REQUEST_STATUSES.map((s) => ({ value: s, label: `${t(`status.${s}`)}${counts ? ` (${counts[s]})` : ''}` })),
  ];
  // Text not sent yet, per request: moving to another one neither carries it over nor loses it.
  const drafts = useRef(new Map<string, RequestDraft>());
  const draftOf = (id: string) => {
    const found = drafts.current.get(id) ?? { comment: '', brief: null, briefBy: 'human' as const };
    drafts.current.set(id, found);
    return found;
  };
  const mineOptions: { value: Mine; label: string }[] = [
    { value: 'any', label: t('filters.mineAny') },
    { value: 'asked', label: t('filters.mineAsked') },
    { value: 'assigned', label: t('filters.mineAssigned') },
  ];

  return (
    <div className="space-y-4">
      <PageHeader
        title={t('title')}
        meta={<WithHelp id="data.requestWhat">{t('meta')}</WithHelp>}
        primary={canWrite ? { label: t('new'), icon: MessageSquarePlus, onClick: () => setCreating(true) } : undefined}
      />
      {usage ? (
        <p className="text-xs text-ink-500 dark:text-ink-400">
          {usage.max == null ? t('usageNoMax', { used: usage.open }) : t('usage', { used: usage.open, max: usage.max })}
        </p>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
        <aside className="space-y-3">
          <Card>
            <div className="space-y-2">
              <div>
                <label className="field" htmlFor="rq-search">{t('filters.search')}</label>
                <input id="rq-search" className={INPUT} value={q} onChange={(e) => setQ(e.target.value)} maxLength={100} />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="field" htmlFor="rq-status">{t('filters.status')}</label>
                  <Select id="rq-status" options={statusOptions} value={status} onChange={(v) => setStatus(v as RequestStatus | '')} />
                </div>
                <div>
                  <label className="field" htmlFor="rq-mine">{t('filters.mine')}</label>
                  <Select id="rq-mine" options={mineOptions} value={mine} onChange={(v) => setMine(v as Mine)} />
                </div>
              </div>
            </div>
          </Card>
          {list.isError ? <RetryErrorCard error={list.error} onRetry={() => void list.refetch()} /> : null}
          {list.data && list.data.items.length === 0 ? (
            <EmptyState
              icon={MessageSquarePlus}
              title={t('empty.title')}
              description={t('empty.body')}
              action={canWrite ? { label: t('new'), onClick: () => setCreating(true) } : undefined}
            />
          ) : null}
          <ul className="space-y-2" aria-label={t('title')}>
            {(list.data?.items ?? []).map((r) => (
              <RequestRow key={r.id} r={r} active={r.id === selected} onPick={() => select(r.id)} />
            ))}
          </ul>
        </aside>
        <section aria-live="polite">
          {selected ? (
            <Card>
              <RequestDetail key={selected} wsId={wsId} requestId={selected} draft={draftOf(selected)} onClose={() => select('')} />
            </Card>
          ) : (
            <p className="rounded-lg bg-ink-50 px-3 py-6 text-center text-sm text-ink-500 dark:bg-ink-900 dark:text-ink-400">
              {t('detail.empty')} <HelpTip id="data.requestWhat" />
            </p>
          )}
        </section>
      </div>

      {creating ? (
        <NewRequestDialog wsId={wsId} open onClose={() => setCreating(false)} onCreated={(r) => select(r.id)} />
      ) : null}
    </div>
  );
}

function RequestRow({ r, active, onPick }: { r: DataRequest; active: boolean; onPick: () => void }) {
  const { t } = useTranslation('requests');
  return (
    <li>
      <button
        type="button"
        onClick={onPick}
        aria-current={active ? 'true' : undefined}
        className={`w-full rounded-xl border px-3 py-2.5 text-left text-sm transition-colors ${
          active
            ? 'border-accent-500 bg-accent-50/50 dark:bg-accent-500/10'
            : 'border-[#ececef] bg-white hover:bg-ink-50 dark:border-ink-800 dark:bg-ink-900 dark:hover:bg-ink-800'
        }`}
      >
        <span className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-ink-500 dark:text-ink-400">{t('row.number', { n: r.number })}</span>
          <RequestStatusPill status={r.status} />
          <PriorityPill priority={r.priority} />
          {r.overdue ? <span className="pill-danger">{t('row.overdue')}</span> : null}
        </span>
        <span className="mt-1 block font-medium text-ink-900 dark:text-ink-50">{r.title}</span>
        <span className="mt-0.5 block text-xs text-ink-500 dark:text-ink-400">
          {r.requester ? t('row.askedBy', { name: r.requester.name }) : ''}
          {' · '}
          {r.assignee ? t('row.assignedTo', { name: r.assignee.name }) : t('row.unassigned')}
          {r.due_date ? ` · ${t('row.due', { date: formatDate(r.due_date) })}` : ''}
        </span>
      </button>
    </li>
  );
}
