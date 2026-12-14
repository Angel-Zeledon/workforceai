import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { StatusChip } from '@/components/deploy/StatusChip';
import { formatRelativeTime } from '@/i18n/format';
import type { InboxItem } from '@/api/inbox';
import { categoryTone, dyn, eventDetail, eventTitle, safeLink, severityTone } from './inbox.helpers';

export interface InboxListProps {
  items: InboxItem[];
  /** Mark one item read or unread. */
  onToggleRead: (item: InboxItem) => void;
  /** Called when an item's link is followed (the bell closes and marks it read). */
  onOpen?: (item: InboxItem) => void;
  compact?: boolean;
}

/** The rows of the bell and of the inbox page: what happened, to what, by whom, and why it reached you. */
export function InboxList({ items, onToggleRead, onOpen, compact = false }: InboxListProps) {
  const { t: tt } = useTranslation('inbox');
  const t = dyn(tt);
  return (
    <ul className="divide-y divide-ink-100 dark:divide-ink-800" data-testid="inbox-list">
      {items.map((it) => {
        const href = safeLink(it.link);
        const title = eventTitle(t, it);
        const detail = eventDetail(t, it);
        const who = it.actor?.name ?? it.actor_label ?? null;
        return (
          <li
            key={it.id}
            data-unread={it.read ? 'false' : 'true'}
            className={`flex items-start gap-3 px-3 ${compact ? 'py-2' : 'py-3'} ${
              it.read ? '' : 'bg-accent-50/50 dark:bg-accent-500/5'
            }`}
          >
            <span
              aria-hidden="true"
              className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${it.read ? 'bg-transparent' : 'bg-accent-600'}`}
            />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                {href ? (
                  <Link
                    to={href}
                    onClick={() => onOpen?.(it)}
                    className="text-[13px] font-medium text-ink-900 hover:underline dark:text-ink-50"
                  >
                    {title}
                  </Link>
                ) : (
                  <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">{title}</span>
                )}
                <StatusChip tone={categoryTone(it.category)}>{t(`categories.${it.category}`)}</StatusChip>
                {it.severity !== 'info' && (
                  <StatusChip tone={severityTone(it.severity)}>{t(`severity.${it.severity}`)}</StatusChip>
                )}
              </div>
              {detail && <p className="mt-0.5 truncate text-[12px] text-ink-600 dark:text-ink-300">{detail}</p>}
              <p className="mt-0.5 text-[11px] text-ink-500 dark:text-ink-400">
                {[
                  t(`reasons.${it.reason}`, { defaultValue: '' }),
                  who ? t('item.by', { name: who }) : '',
                  formatRelativeTime(it.created_at),
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </p>
            </div>
            <button
              type="button"
              onClick={() => onToggleRead(it)}
              className="shrink-0 rounded px-1.5 py-0.5 text-[11px] text-ink-500 hover:bg-ink-100 hover:text-ink-800 dark:hover:bg-ink-800 dark:hover:text-ink-100"
            >
              {it.read ? t('item.markUnread') : t('item.markRead')}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
