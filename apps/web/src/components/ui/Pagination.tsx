import { ChevronLeft, ChevronRight } from 'lucide-react';

export const DEFAULT_PAGE_SIZE = 20;

/** Slice helper shared by paginated lists. */
export function paginate<T>(items: T[], page: number, pageSize = DEFAULT_PAGE_SIZE): T[] {
  return items.slice(page * pageSize, (page + 1) * pageSize);
}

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
  if (total <= pageSize) return null;
  const pages = Math.ceil(total / pageSize);
  const from = page * pageSize + 1;
  const to = Math.min(total, (page + 1) * pageSize);
  const btn =
    'h-7 w-7 inline-flex items-center justify-center rounded-md border border-[#ececef] dark:border-ink-800 text-ink-600 dark:text-ink-300 hover:bg-ink-50 dark:hover:bg-ink-800 disabled:opacity-40 disabled:pointer-events-none';
  return (
    <nav
      aria-label="Pagination"
      className={`flex items-center justify-between gap-3 text-xs text-ink-500 ${className}`}
    >
      <span>
        {from}-{to} of {total}
      </span>
      <span className="flex items-center gap-1.5">
        <button
          type="button"
          className={btn}
          aria-label="Previous page"
          disabled={page <= 0}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft size={14} aria-hidden />
        </button>
        <span>
          Page {page + 1} of {pages}
        </span>
        <button
          type="button"
          className={btn}
          aria-label="Next page"
          disabled={page >= pages - 1}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight size={14} aria-hidden />
        </button>
      </span>
    </nav>
  );
}
