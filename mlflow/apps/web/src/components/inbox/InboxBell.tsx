import { useEffect, useRef, useState } from 'react';
import { Bell } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { inboxApi, type InboxItem } from '@/api/inbox';
import { useAuthStore } from '@/state/auth';
import { useSoundSettings } from '@/state/sounds';
import { useInboxSound } from '@/hooks/useSoundCues';
import { InboxList } from './InboxList';

/** How often the number on the bell is refreshed (ms). */
export const BELL_POLL_MS = 60_000;

export interface InboxBellProps {
  /** Workspace whose inbox page the footer link opens; defaults to the one in the URL. */
  wsId?: string;
}

/**
 * The bell: the number of unread items, and a panel with the latest ones.
 * Mounted by the app shell; it needs no props inside a workspace page.
 */
export function InboxBell({ wsId: wsProp }: InboxBellProps) {
  const { t } = useTranslation('inbox');
  const params = useParams<{ wsId?: string }>();
  const wsId = wsProp ?? params.wsId;
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement | null>(null);

  const unread = useQuery({
    queryKey: ['inbox', 'unread'],
    queryFn: () => inboxApi.unreadCount(),
    refetchInterval: BELL_POLL_MS,
    retry: false,
  });
  // Notification sounds: look at the newest unread items only when the count changes.
  useSoundSettings();
  const selfId = useAuthStore((s) => s.user?.id ?? null);
  const fresh = useQuery({
    queryKey: ['inbox', 'sound', unread.data ?? 0],
    queryFn: () => inboxApi.list({ unread: true, limit: 10 }),
    enabled: unread.isSuccess,
    retry: false,
    staleTime: Infinity,
  });
  useInboxSound(fresh.data?.items, selfId);
  const latest = useQuery({
    queryKey: ['inbox', 'latest'],
    queryFn: () => inboxApi.list({ limit: 8 }),
    enabled: open,
    retry: false,
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['inbox'] });
  };
  const mark = useMutation({
    mutationFn: (body: { ids?: string[]; all?: boolean; read?: boolean }) => inboxApi.markRead(body),
    onSuccess: refresh,
  });

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const count = unread.data ?? 0;
  const label = count > 0 ? t('bell.labelUnread', { count }) : t('bell.label');
  const toggle = (it: InboxItem) => mark.mutate({ ids: [it.id], read: !it.read });
  const items = latest.data?.items ?? [];

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-label={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="relative inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-600 hover:bg-ink-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-ink-300 dark:hover:bg-ink-800"
      >
        <Bell className="h-[18px] w-[18px]" aria-hidden="true" />
        {count > 0 && (
          <span
            data-testid="bell-badge"
            className="absolute -right-0.5 -top-0.5 min-w-[16px] rounded-full bg-danger-600 px-1 text-center text-[10px] font-semibold leading-4 text-white"
          >
            {count > 99 ? '99+' : count}
          </span>
        )}
      </button>
      {open && (
        <div
          role="dialog"
          aria-label={t('bell.label')}
          className="absolute right-0 z-50 mt-2 w-[22rem] max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-xl border border-ink-200 bg-white shadow-xl dark:border-ink-700 dark:bg-ink-900"
        >
          <div className="flex items-center justify-between border-b border-ink-100 px-3 py-2 dark:border-ink-800">
            <h2 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t('bell.label')}</h2>
            <button
              type="button"
              disabled={count === 0 || mark.isPending}
              onClick={() => mark.mutate({ all: true })}
              className="text-[12px] text-accent-700 hover:underline disabled:cursor-not-allowed disabled:opacity-50 dark:text-accent-400"
            >
              {t('bell.markAllRead')}
            </button>
          </div>
          <div className="max-h-[26rem] overflow-y-auto">
            {latest.isLoading ? (
              <p className="px-3 py-6 text-center text-[12px] text-ink-500">{t('bell.loading')}</p>
            ) : latest.isError ? (
              <p role="alert" className="px-3 py-6 text-center text-[12px] text-danger-700 dark:text-danger-500">
                {t('bell.error')}
              </p>
            ) : items.length === 0 ? (
              <p className="px-3 py-6 text-center text-[12px] text-ink-500">{t('bell.empty')}</p>
            ) : (
              <InboxList
                compact
                items={items}
                onToggleRead={toggle}
                onOpen={(it) => {
                  if (!it.read) mark.mutate({ ids: [it.id] });
                  setOpen(false);
                }}
              />
            )}
          </div>
          <div className="border-t border-ink-100 px-3 py-2 text-right dark:border-ink-800">
            <Link
              to={wsId ? `/workspaces/${wsId}/inbox` : '/workspaces'}
              onClick={() => setOpen(false)}
              className="text-[12px] font-medium text-accent-700 hover:underline dark:text-accent-400"
            >
              {t('bell.openInbox')}
            </Link>
          </div>
        </div>
      )}
    </div>
  );
}
