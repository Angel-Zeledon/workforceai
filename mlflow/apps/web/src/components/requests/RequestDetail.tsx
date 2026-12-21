/** One request: its facts, brief, deliverables, conversation and the actions the caller may take. */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { localizeCode } from '@/api/errors';
import { requestsApi, type AcceptResult, type DataRequest } from '@/api/requests';
import { AcceptDialog, DeclineDialog, DeliverDialog, LinkPicker } from '@/components/requests/RequestDialogs';
import { contextPath, deliverablePath } from '@/components/requests/requestPaths';
import { PriorityPill, RequestStatusPill } from '@/components/requests/requestUi';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatDate, formatDateTime } from '@/i18n/format';
import { useAuthStore } from '@/state/auth';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

type Dialogs = 'accept' | 'decline' | 'deliver' | null;

/** What is being written for one request; the page keeps it while another request is open. */
export interface RequestDraft {
  comment: string;
  brief: string | null;
  briefBy: 'human' | 'assistant';
}

export function RequestDetail({ wsId, requestId, draft: kept, onClose }: { wsId: string; requestId: string; draft: RequestDraft; onClose: () => void }) {
  const { t } = useTranslation('requests');
  const qc = useQueryClient();
  const me = useAuthStore((s) => s.user);
  const { isAdmin } = useWorkspaceAccess(wsId);
  const [dialog, setDialog] = useState<Dialogs>(null);
  const [comment, showComment] = useState(kept.comment);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editBrief, showBrief] = useState<string | null>(kept.brief);
  const [draftBy, showDraftBy] = useState<'human' | 'assistant'>(kept.briefBy);
  const [draftNote, setDraftNote] = useState<string | null>(null);
  // Written through to the page's copy, also when an answer arrives after this request was closed.
  const setComment = (v: string) => {
    kept.comment = v;
    showComment(v);
  };
  const setEditBrief = (v: string | null) => {
    kept.brief = v;
    showBrief(v);
  };
  const setDraftBy = (v: RequestDraft['briefBy']) => {
    kept.briefBy = v;
    showDraftBy(v);
  };

  const key = ['request', wsId, requestId];
  const req = useQuery({ queryKey: key, queryFn: () => requestsApi.get(wsId, requestId), enabled: !!requestId });
  const team = useQuery({ queryKey: ['request-triage-users', wsId], queryFn: () => requestsApi.triageUsers(wsId), retry: false });

  const refresh = (r?: DataRequest) => {
    if (r) qc.setQueryData(key, r);
    void qc.invalidateQueries({ queryKey: ['requests', wsId] });
    void qc.invalidateQueries({ queryKey: key });
  };
  const act = useMutation({
    mutationFn: (fn: () => Promise<DataRequest>) => fn(),
    onSuccess: (r) => {
      setError(null);
      refresh(r);
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const send = useMutation({
    mutationFn: () => requestsApi.comment(wsId, requestId, comment.trim()),
    onSuccess: (r) => {
      setComment('');
      setError(null);
      refresh(r);
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const draft = useMutation({
    mutationFn: () => requestsApi.draftBrief(wsId, requestId),
    onSuccess: (d) => {
      setEditBrief(d.brief);
      setDraftBy(d.source === 'llm' ? 'assistant' : 'human');
      setDraftNote(d.source === 'llm' ? t('detail.draftNote') : t('detail.draftTemplate'));
      setError(null);
    },
    onError: (e) => setError(errorMessage(e)),
  });
  const saveBrief = useMutation({
    mutationFn: () => requestsApi.saveBrief(wsId, requestId, (editBrief ?? '').trim(), draftBy),
    onSuccess: (r) => {
      setEditBrief(null);
      setDraftNote(null);
      refresh(r);
    },
    onError: (e) => setError(errorMessage(e)),
  });

  const r = req.data;
  if (req.isError) return <ErrorBanner error={req.error} />;
  if (!r) return null;

  const isTeam = isAdmin || (team.data ?? []).some((u) => u.id === me?.id);
  const mine = r.requester?.id === me?.id || isAdmin;
  const live = r.status === 'open' || r.status === 'accepted' || r.status === 'in_progress';
  const ctxPath = contextPath(wsId, r);
  const assigneeOptions = [{ value: '', label: t('form.anyone') }, ...(team.data ?? []).map((u) => ({ value: u.id, label: u.name }))];
  const done = (res: AcceptResult) => {
    setDialog(null);
    const parts: string[] = [];
    if (res.setup.project_id) parts.push(t('accept.resultProject'));
    if (res.setup.materialization) {
      parts.push(t('accept.resultDataset', { v: res.setup.materialization.version ?? '', rows: res.setup.materialization.rows }));
    }
    if (res.setup.materialize_error) parts.push(t('accept.resultDatasetError', { message: localizeCode(res.setup.materialize_error.code, null, null) ?? res.setup.materialize_error.message }));
    setNotice(t('accept.result', { what: parts.join(' ') }).trim());
    refresh(res.request);
  };

  return (
    <article className="space-y-4" aria-label={`#${r.number} ${r.title}`}>
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-ink-500 dark:text-ink-400">{t('row.number', { n: r.number })}</span>
          <RequestStatusPill status={r.status} />
          <PriorityPill priority={r.priority} />
          <HelpTip id="data.requestStatus" />
          {r.overdue ? <span className="pill-danger">{t('row.overdue')}</span> : null}
          <Button variant="ghost" className="ml-auto" onClick={onClose}>{t('detail.close')}</Button>
        </div>
        <h2 className="text-lg font-semibold text-ink-900 dark:text-ink-50">{r.title}</h2>
      </header>

      {notice ? <p role="status" className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">{notice}</p> : null}
      {error ? <p role="alert" className="text-sm text-red-700 dark:text-red-300">{error}</p> : null}

      <div className="flex flex-wrap gap-2">
        {isTeam && r.status === 'open' ? (
          <>
            <Button variant="primary" onClick={() => setDialog('accept')}>{t('actions.accept')}</Button>
            <Button onClick={() => setDialog('decline')}>{t('actions.decline')}</Button>
          </>
        ) : null}
        {isTeam && r.status === 'accepted' ? (
          <Button variant="primary" disabled={act.isPending} onClick={() => act.mutate(() => requestsApi.start(wsId, r.id))}>{t('actions.start')}</Button>
        ) : null}
        {isTeam && (r.status === 'accepted' || r.status === 'in_progress') ? (
          <>
            <Button variant={r.status === 'in_progress' ? 'primary' : 'secondary'} onClick={() => setDialog('deliver')}>{t('actions.deliver')}</Button>
            <Button onClick={() => setDialog('decline')}>{t('actions.decline')}</Button>
          </>
        ) : null}
        {mine && live ? (
          <Button variant="ghost" disabled={act.isPending} onClick={() => act.mutate(() => requestsApi.cancel(wsId, r.id))}>{t('actions.cancel')}</Button>
        ) : null}
        {(mine || isTeam) && !live ? (
          <Button disabled={act.isPending} onClick={() => act.mutate(() => requestsApi.reopen(wsId, r.id))}>{t('actions.reopen')}</Button>
        ) : null}
      </div>

      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-ink-500">{t('detail.requester')}</dt>
          <dd>{r.requester?.name ?? '-'}</dd>
        </div>
        <div>
          <dt className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-ink-500">
            {t('detail.assignee')} <HelpTip id="data.requestAssignee" />
          </dt>
          <dd>
            {isTeam && live ? (
              <Select
                aria-label={t('actions.assign')}
                options={assigneeOptions}
                value={r.assignee?.id ?? ''}
                onChange={(v) => act.mutate(() => requestsApi.assign(wsId, r.id, v || null))}
              />
            ) : (
              (r.assignee?.name ?? t('row.unassigned'))
            )}
          </dd>
        </div>
        {r.target_metric ? (
          <div>
            <dt className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-ink-500">
              {t('detail.metric')} <HelpTip id="data.requestMetric" />
            </dt>
            <dd>{r.target_metric}</dd>
          </div>
        ) : null}
        {r.due_date ? (
          <div>
            <dt className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-ink-500">
              {t('form.due')} <HelpTip id="data.requestDue" />
            </dt>
            <dd>{formatDate(r.due_date)}</dd>
          </div>
        ) : null}
        {r.context.kind !== 'none' ? (
          <div className="sm:col-span-2">
            <dt className="flex items-center gap-1 text-xs font-semibold uppercase tracking-wide text-ink-500">
              {t('detail.context')} <HelpTip id="data.requestAbout" />
            </dt>
            <dd>
              {t(`context.${r.context.kind}`)}
              {r.context.name ? `: ${r.context.name}` : ''}{' '}
              {ctxPath ? <Link className="text-accent-700 underline dark:text-accent-400" to={ctxPath}>{t('detail.openContext')}</Link> : null}
            </dd>
          </div>
        ) : null}
      </dl>

      <section>
        <h3 className="mb-1 text-sm font-semibold">{t('detail.question')}</h3>
        <p className="whitespace-pre-wrap text-sm text-ink-700 dark:text-ink-200">{r.question}</p>
        {r.decline_reason ? (
          <p className="mt-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-200">
            <span className="font-semibold">{t('detail.declineReason')}:</span> {r.decline_reason}
          </p>
        ) : null}
      </section>

      <section className="space-y-1">
        <div className="flex items-center gap-2">
          <h3 className="flex items-center gap-1 text-sm font-semibold">{t('detail.brief')} <HelpTip id="data.requestBrief" /></h3>
          {isTeam && live && editBrief === null ? (
            <>
              <Button variant="ghost" onClick={() => { setEditBrief(r.brief ?? ''); setDraftBy('human'); }}>{t('detail.editBrief')}</Button>
              <Button variant="ghost" disabled={draft.isPending} onClick={() => draft.mutate()}>
                {draft.isPending ? t('detail.drafting') : t('detail.draftBrief')}
              </Button>
              <HelpTip id="data.requestDraft" />
            </>
          ) : null}
        </div>
        {editBrief !== null ? (
          <div className="space-y-2">
            {draftNote ? <p className="text-xs text-ink-500 dark:text-ink-400">{draftNote}</p> : null}
            <textarea aria-label={t('detail.brief')} className={INPUT} rows={8} value={editBrief} maxLength={8000} onChange={(e) => setEditBrief(e.target.value)} />
            <div className="flex gap-2">
              <Button variant="primary" disabled={!editBrief.trim() || saveBrief.isPending} onClick={() => saveBrief.mutate()}>{t('detail.saveBrief')}</Button>
              <Button onClick={() => { setEditBrief(null); setDraftNote(null); }}>{t('actions.back')}</Button>
            </div>
          </div>
        ) : r.brief ? (
          <>
            <p className="whitespace-pre-wrap text-sm text-ink-700 dark:text-ink-200">{r.brief}</p>
            {r.brief_by ? <p className="text-xs text-ink-500 dark:text-ink-400">{t(`detail.briefBy.${r.brief_by}`)}</p> : null}
          </>
        ) : (
          <p className="text-sm text-ink-500 dark:text-ink-400">{t('detail.briefNone')}</p>
        )}
      </section>

      {r.project_id || r.data_source_id ? (
        <section className="flex flex-wrap gap-4 text-sm">
          {r.project_id ? (
            <Link className="text-accent-700 underline dark:text-accent-400" to={`/workspaces/${wsId}/projects/${r.project_id}`}>
              {t('detail.projectOpen')}
            </Link>
          ) : null}
          {r.data_source_id ? (
            <Link className="text-accent-700 underline dark:text-accent-400" to={`/workspaces/${wsId}/datasets/${r.data_source_id}`}>
              {t('detail.datasetOpen')}
            </Link>
          ) : null}
        </section>
      ) : null}

      <section className="space-y-2">
        <h3 className="flex items-center gap-1 text-sm font-semibold">{t('detail.deliverables')} <HelpTip id="data.requestDeliverables" /></h3>
        {r.deliverables.length === 0 ? <p className="text-sm text-ink-500 dark:text-ink-400">{t('detail.noDeliverables')}</p> : null}
        <ul className="space-y-1 text-sm">
          {r.deliverables.map((d) => {
            const to = deliverablePath(wsId, d.kind, d.id);
            return (
              <li key={`${d.kind}:${d.id}`} className="flex items-center gap-2">
                <span className="pill-neutral">{t(`kinds.${d.kind}`)}</span>
                {to ? <Link className="text-accent-700 underline dark:text-accent-400" to={to}>{d.name}</Link> : <span>{d.name}</span>}
                {isTeam ? (
                  <button type="button" className="text-xs text-ink-500 underline" onClick={() => act.mutate(() => requestsApi.unlink(wsId, r.id, d.kind, d.id))}>
                    {t('actions.unlink')}
                  </button>
                ) : null}
              </li>
            );
          })}
        </ul>
        {isTeam && live ? (
          <LinkPicker idPrefix="rd" wsId={wsId} disabled={act.isPending} onAdd={(l) => act.mutate(() => requestsApi.link(wsId, r.id, [l]))} />
        ) : null}
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">{t('detail.conversation')}</h3>
        <ol className="space-y-2">
          {(r.events ?? []).map((e) => (
            <li key={e.id} className="rounded-lg border border-ink-100 px-3 py-2 text-sm dark:border-ink-800">
              <p className="text-xs text-ink-500 dark:text-ink-400">
                {e.actor?.name ?? '-'} · {formatDateTime(e.created_at)}
              </p>
              {e.kind === 'comment' ? (
                <p className="whitespace-pre-wrap">{e.body}</p>
              ) : (
                <p className="text-ink-600 dark:text-ink-300">{eventText(t as unknown as Translate, e)}</p>
              )}
            </li>
          ))}
        </ol>
        <div>
          <HelpLabel htmlFor="rq-comment" help="data.requestComment">{t('detail.comment')}</HelpLabel>
          <textarea id="rq-comment" className={INPUT} rows={3} value={comment} maxLength={5000}
            placeholder={t('detail.commentPlaceholder')} onChange={(e) => setComment(e.target.value)} />
          <div className="mt-2">
            <Button variant="primary" disabled={!comment.trim() || send.isPending} onClick={() => send.mutate()}>{t('detail.send')}</Button>
          </div>
        </div>
      </section>

      {dialog === 'accept' ? (
        <AcceptDialog wsId={wsId} request={r} team={team.data ?? []} meId={me?.id ?? null} onClose={() => setDialog(null)} onDone={done} />
      ) : null}
      {dialog === 'decline' ? (
        <DeclineDialog wsId={wsId} request={r} onClose={() => setDialog(null)} onDone={() => { setDialog(null); refresh(); }} />
      ) : null}
      {dialog === 'deliver' ? (
        <DeliverDialog wsId={wsId} request={r} onClose={() => setDialog(null)} onDone={() => { setDialog(null); refresh(); }} />
      ) : null}
    </article>
  );
}

type Translate = (key: string, options?: Record<string, unknown>) => string;

function eventText(t: Translate, e: NonNullable<DataRequest['events']>[number]): string {
  const meta = (e.meta ?? {}) as Record<string, unknown>;
  switch (e.kind) {
    case 'status':
      if (meta.edited) return t('detail.events.statusEdited');
      return t('detail.events.status', {
        from: meta.from ? t(`status.${String(meta.from)}`) : '-',
        to: t(`status.${String(meta.to)}`),
      }) + (e.body ? `: ${e.body}` : '');
    case 'assign':
      return t('detail.events.assign');
    case 'link':
      return meta.removed ? t('detail.events.unlinked') : t('detail.events.link', { name: e.body ?? '' });
    case 'brief':
      return t('detail.events.brief');
    default:
      return t('detail.events.materialize');
  }
}
