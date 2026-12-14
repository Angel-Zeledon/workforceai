import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { formatInteger } from '@/i18n/format';
import { DEFAULT_PAGE_SIZE } from './paginate';

export interface PaginationProps {
  /** Zero-based current page. */
  page: number;
  total: number;
  pageSize?: number;
  onPage: (page: number) => void;
  className?: string;
}

/** "1-20 of 85" footer with prev/next. Renders nothing for a single page. */
export function Pagination({
  page,
  total,
  pageSize = DEFAULT_PAGE_SIZE,
  onPage,
  className = '',
}: PaginationProps) {
  const { t } = useTranslation();
  if (total <= pageSize) return null;
  const pages = Math.ceil(total / pageSize);
  const from = page * pageSize + 1;
  const to = Math.min(total, (page + 1) * pageSize);
  const btn =
    'h-7 w-7 inline-flex items-center justify-center rounded-md border border-[#ececef] dark:border-ink-800 text-ink-600 dark:text-ink-300 hover:bg-ink-50 dark:hover:bg-ink-800 disabled:opacity-40 disabled:pointer-events-none';
  return (
    <nav
      aria-label={t('pagination.label')}
      className={`flex items-center justify-between gap-3 text-xs text-ink-500 ${className}`}
    >
      <span>
        {t('pagination.range', { from: formatInteger(from), to: formatInteger(to), total: formatInteger(total) })}
      </span>
      <span className="flex items-center gap-1.5">
        <button
          type="button"
          className={btn}
          aria-label={t('pagination.previous')}
          disabled={page <= 0}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft size={14} aria-hidden />
        </button>
        <span>{t('pagination.page', { page: formatInteger(page + 1), pages: formatInteger(pages) })}</span>
        <button
          type="button"
          className={btn}
          aria-label={t('pagination.next')}
          disabled={page >= pages - 1}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight size={14} aria-hidden />
        </button>
      </span>
    </nav>
  );
}
