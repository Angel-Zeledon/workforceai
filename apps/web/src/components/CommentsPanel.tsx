/**
 * Comment thread for an experiment, a pipeline spec (family) or a run.
 *
 * Reads need viewer access; posting needs editor (the composer is hidden
 * for read-only members, who see a one-line notice instead). Authors edit
 * and delete their own comments; workspace admins may delete any (the API
 * reports both as `can_edit` / `can_delete` per comment). Typing `@` in
 * the composer suggests project members by handle.
 */

import { useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { Lock, MessageSquare, Pencil, Send, Trash2 } from 'lucide-react';
import { commentsApi, projectMembersApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { CommentRead, CommentTargetType, ProjectMember } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { Markdown } from '@/components/Markdown';
import { commentsKey, mentionQuery } from '@/components/comments.helpers';
import { formatDate, formatDateTime } from '@/i18n/format';
import { projectAccessQuery } from '@/hooks/useProjectAccess';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

export interface CommentsPanelProps {
  target: CommentTargetType;
  targetId: string;
  /** Owning project; drives the composer permission and @mention suggestions. */
  projectId: string | null | undefined;
  /** Workspace of a registered model or deployment (those have no project): its writers may comment. */
  workspaceId?: string | null;
  className?: string;
}

const MAX_CHARS = 10_000;

function initials(name: string): string {
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '?') + (parts[1]?.[0] ?? '')).toUpperCase();
}

function when(t: TFunction<'models'>, iso: string): string {
  const d = new Date(iso);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return t('comments.justNow');
  if (diff < 3600) return t('comments.minutesAgo', { n: Math.floor(diff / 60) });
  if (diff < 86_400) return t('comments.hoursAgo', { n: Math.floor(diff / 3600) });
  return formatDate(d, 'date');
}

export function CommentsPanel({ target, targetId, projectId, workspaceId, className = '' }: CommentsPanelProps) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const key = commentsKey(target, targetId);

  const comments = useQuery({
    queryKey: key,
    queryFn: () => commentsApi.list(target, targetId),
    enabled: !!targetId,
  });
  const access = useQuery(projectAccessQuery(projectId));
  const members = useQuery({
    queryKey: ['project-members', projectId],
    queryFn: () => projectMembersApi.list(projectId!),
    enabled: !!projectId && access.data?.can_edit === true,
  });

  const create = useMutation({
    mutationFn: (body: string) => commentsApi.create(target, targetId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });

  const workspaceLevel = target === 'registered_model' || target === 'deployment' || target === 'dashboard';
  const wsAccess = useWorkspaceAccess(workspaceLevel ? workspaceId : null);
  const canComment = workspaceLevel ? wsAccess.canWrite : access.data?.can_edit === true;
  const items = comments.data?.items ?? [];

  return (
    <section aria-label={t('comments.aria')} className={`space-y-3 ${className}`}>
      {comments.isLoading && <p className="text-sm text-ink-500">{t('comments.loading')}</p>}
      {comments.error && <ErrorBanner error={comments.error} />}

      {comments.data && items.length === 0 && (
        <EmptyState
          icon={MessageSquare}
          title={t('comments.emptyTitle')}
          description={canComment ? t('comments.emptyBodyEditor') : t('comments.emptyBodyViewer')}
        />
      )}

      {items.length > 0 && (
        <ol className="space-y-2">
          {items.map((c) => (
            <CommentItem key={c.id} comment={c} queryKey={key} members={members.data?.items} />
          ))}
        </ol>
      )}

      {(workspaceLevel ? !wsAccess.isLoading : !!access.data) && !canComment && (
        <p className="flex items-center gap-1.5 text-xs text-ink-500">
          <Lock className="h-3.5 w-3.5" aria-hidden />
          {workspaceLevel ? t('govern2.comments.workspaceReadOnly') : t('comments.readOnly')}
        </p>
      )}

      {canComment && (
        <Composer
          members={members.data?.items ?? []}
          pending={create.isPending}
          error={create.error ? errorMessage(create.error) : null}
          submitLabel={t('comments.submit')}
          onSubmit={(body) => create.mutateAsync(body).then(() => undefined)}
        />
      )}
    </section>
  );
}

function CommentItem({
  comment: c,
  queryKey,
  members,
}: {
  comment: CommentRead;
  queryKey: readonly unknown[];
  members: ProjectMember[] | undefined;
}) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const update = useMutation({
    mutationFn: (body: string) => commentsApi.update(c.id, body),
    onSuccess: () => {
      setEditing(false);
      return qc.invalidateQueries({ queryKey });
    },
  });
  const remove = useMutation({
    mutationFn: () => commentsApi.remove(c.id),
    onSuccess: () => qc.invalidateQueries({ queryKey }),
  });
  const mentioned = useMemo(
    () => new Set(c.mentions.map((m) => m.handle.toLowerCase())),
    [c.mentions],
  );
  const name = c.author?.display_name || c.author?.email || t('comments.deletedUser');

  return (
    <li className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex items-start gap-2.5">
        <span
          aria-hidden
          className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-50 text-[11px] font-semibold text-accent-700 dark:bg-accent-500/15 dark:text-accent-300"
        >
          {initials(name)}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{name}</span>
            <time
              dateTime={c.created_at}
              title={formatDateTime(c.created_at)}
              className="text-xs text-ink-500 dark:text-ink-400"
            >
              {when(t, c.created_at)}
            </time>
            {c.edited_at && (
              <span className="text-xs text-ink-500 dark:text-ink-400" title={formatDateTime(c.edited_at)}>
                {t('comments.edited')}
              </span>
            )}
            {!editing && (c.can_edit || c.can_delete) && (
              <span className="ml-auto flex items-center gap-0.5">
                {c.can_edit && (
                  <button
                    type="button"
                    aria-label={t('comments.editAria')}
                    title={t('actions.edit', { ns: 'common' })}
                    onClick={() => {
                      setConfirming(false);
                      setEditing(true);
                    }}
                    className="rounded-md p-1 text-ink-500 dark:text-ink-400 hover:bg-ink-100 hover:text-ink-700 dark:hover:bg-ink-800 dark:hover:text-ink-200"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                )}
                {c.can_delete && (
                  <button
                    type="button"
                    aria-label={t('comments.deleteAria')}
                    title={t('actions.delete', { ns: 'common' })}
                    onClick={() => setConfirming(true)}
                    className="rounded-md p-1 text-ink-500 dark:text-ink-400 hover:bg-danger-50 hover:text-danger-600 dark:hover:bg-danger-500/15"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </span>
            )}
          </div>

          {editing ? (
            <div className="mt-2">
              <Composer
                members={members ?? []}
                initial={c.body}
                pending={update.isPending}
                error={update.error ? errorMessage(update.error) : null}
                submitLabel={t('actions.save', { ns: 'common' })}
                onSubmit={(body) => update.mutateAsync(body).then(() => undefined)}
                onCancel={() => {
                  update.reset();
                  setEditing(false);
                }}
              />
            </div>
          ) : (
            <Markdown
              source={c.body}
              mentions={mentioned}
              className="mt-1 text-ink-800 dark:text-ink-200"
            />
          )}

          {confirming && (
            <div
              role="alert"
              className="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-danger-50 px-2.5 py-1.5 text-xs text-danger-700 dark:bg-danger-500/15 dark:text-danger-500"
            >
              <span>{t('comments.deleteConfirm')}</span>
              <span className="ml-auto flex gap-1.5">
                <Button variant="ghost" onClick={() => setConfirming(false)}>
                  {t('actions.cancel', { ns: 'common' })}
                </Button>
                <button
                  type="button"
                  className="inline-flex items-center rounded-[9px] border border-danger-600 bg-danger-600 px-[13px] py-[7px] text-[13px] font-medium text-white hover:bg-danger-500 disabled:opacity-50"
                  disabled={remove.isPending}
                  onClick={() => remove.mutate()}
                >
                  {remove.isPending ? t('comments.deleting') : t('actions.delete', { ns: 'common' })}
                </button>
              </span>
            </div>
          )}
          {remove.error && <ErrorBanner error={remove.error} className="mt-1" />}
        </div>
      </div>
    </li>
  );
}

function Composer({
  members,
  initial = '',
  pending,
  error,
  submitLabel,
  onSubmit,
  onCancel,
}: {
  members: ProjectMember[];
  initial?: string;
  pending: boolean;
  error: string | null;
  submitLabel: string;
  onSubmit: (body: string) => Promise<void>;
  onCancel?: () => void;
}) {
  const { t } = useTranslation('models');
  const [text, setText] = useState(initial);
  const [caret, setCaret] = useState(initial.length);
  const [active, setActive] = useState(0);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const ref = useRef<HTMLTextAreaElement>(null);

  const query = mentionQuery(text, caret);
  const suggestions = useMemo(() => {
    if (query === null || dismissed === caret) return [];
    const q = query.toLowerCase();
    return members
      .filter((m) => m.role !== null && m.is_active)
      .filter(
        (m) =>
          m.handle.toLowerCase().startsWith(q) ||
          m.email.toLowerCase().startsWith(q) ||
          (m.display_name ?? '').toLowerCase().includes(q),
      )
      .slice(0, 6);
  }, [members, query, dismissed, caret]);
  const open = suggestions.length > 0;
  const trimmed = text.trim();

  const pick = (m: ProjectMember) => {
    const before = text.slice(0, caret).replace(/@[\w.+@-]*$/, `@${m.handle} `);
    const next = before + text.slice(caret);
    setText(next);
    setCaret(before.length);
    setActive(0);
    requestAnimationFrame(() => {
      ref.current?.focus();
      ref.current?.setSelectionRange(before.length, before.length);
    });
  };

  const submit = () => {
    if (!trimmed || pending || trimmed.length > MAX_CHARS) return;
    onSubmit(trimmed)
      .then(() => {
        if (!initial) {
          setText('');
          setCaret(0);
        }
      })
      .catch(() => undefined);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const step = e.key === 'ArrowDown' ? 1 : -1;
        setActive((a) => (a + step + suggestions.length) % suggestions.length);
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        pick(suggestions[Math.min(active, suggestions.length - 1)]!);
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        setDismissed(caret);
        return;
      }
    }
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      submit();
    } else if (e.key === 'Escape' && onCancel) {
      onCancel();
    }
  };

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      className="space-y-2"
    >
      <div className="relative">
        <textarea
          ref={ref}
          aria-label={initial ? t('comments.editAria') : t('comments.writeAria')}
          className="input min-h-[76px] w-full resize-y text-[13.5px]"
          placeholder={t('comments.placeholder')}
          value={text}
          maxLength={MAX_CHARS}
          onChange={(e) => {
            setText(e.target.value);
            setCaret(e.target.selectionStart);
            setActive(0);
          }}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
          onKeyDown={onKeyDown}
          aria-autocomplete="list"
          aria-expanded={open}
        />
        {open && (
          <ul
            role="listbox"
            aria-label={t('comments.mentionAria')}
            className="absolute left-0 right-0 top-full z-20 mt-1 max-h-56 overflow-y-auto rounded-lg border border-ink-200 bg-white py-1 shadow-soft-2 sm:right-auto sm:w-72 dark:border-ink-700 dark:bg-ink-900"
          >
            {suggestions.map((m, i) => (
              <li
                key={m.user_id}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(m);
                }}
                onMouseEnter={() => setActive(i)}
                className={`flex cursor-pointer items-center gap-2 px-2.5 py-1.5 text-[13px] ${
                  i === active
                    ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-300'
                    : 'text-ink-700 dark:text-ink-200'
                }`}
              >
                <span className="truncate font-medium">{m.display_name || m.email}</span>
                <span className="ml-auto truncate font-mono text-[11px] text-ink-500 dark:text-ink-400">
                  @{m.handle}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <span className="mr-auto hidden text-[11px] text-ink-500 dark:text-ink-400 sm:inline">
          {t('comments.sendHint')}
        </span>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel} disabled={pending}>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
        )}
        <Button
          type="submit"
          variant="primary"
          icon={initial ? undefined : Send}
          disabled={!trimmed || pending || (!!initial && trimmed === initial.trim())}
        >
          {pending ? t('states.saving', { ns: 'common' }) : submitLabel}
        </Button>
      </div>
    </form>
  );
}
