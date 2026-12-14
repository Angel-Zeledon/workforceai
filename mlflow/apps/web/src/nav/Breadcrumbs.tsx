import type { ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { BreadcrumbHostContext, useBreadcrumbs } from '@/nav/useBreadcrumbs';

export interface BreadcrumbsProps {
  className?: string;
}

/**
 * The registry breadcrumb: `Workspace > Project > Runs > Run #a1b2c3`.
 * Ancestors are links, the current page is `aria-current="page"`. Under the
 * md breakpoint only the current page is shown (the shell adds an up-arrow).
 */
export function Breadcrumbs({ className = '' }: BreadcrumbsProps) {
  const { t } = useTranslation('nav');
  const crumbs = useBreadcrumbs();
  if (crumbs.length === 0) return null;
  return (
    <nav aria-label={t('core.breadcrumb')} className={`min-w-0 ${className}`}>
      <ol className="flex min-w-0 items-center gap-1 whitespace-nowrap text-[13px] text-ink-500 dark:text-ink-400">
        {crumbs.map((c, i) => (
          <li
            key={c.id}
            className={`min-w-0 items-center gap-1 ${c.current ? 'flex' : 'hidden md:flex'}`}
          >
            {i > 0 ? (
              <ChevronRight
                aria-hidden
                className={`h-3.5 w-3.5 shrink-0 text-ink-400 dark:text-ink-500 ${c.current ? 'hidden md:block' : ''}`}
              />
            ) : null}
            {c.current ? (
              <span
                aria-current="page"
                className="truncate px-1.5 py-0.5 font-medium text-ink-900 dark:text-ink-50"
              >
                {c.label}
              </span>
            ) : c.to ? (
              <Link
                to={c.to}
                className="max-w-[14rem] truncate rounded-md px-1.5 py-0.5 hover:bg-ink-100 hover:text-ink-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:hover:bg-ink-800 dark:hover:text-ink-50"
              >
                {c.label}
              </Link>
            ) : (
              <span className="max-w-[14rem] truncate px-1.5 py-0.5">{c.label}</span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}

/**
 * Wrap the whole shell (top bar + page outlet) in this once the top bar
 * renders `<Breadcrumbs />`: v2 `PageHeader`s then stop rendering it inline.
 */
export function BreadcrumbHost({ children }: { children: ReactNode }) {
  return <BreadcrumbHostContext.Provider value>{children}</BreadcrumbHostContext.Provider>;
}
