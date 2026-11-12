import type { ReactNode } from 'react';

export interface PageHeaderProps {
  title: ReactNode;
  /** One-line description under the title. */
  subtitle?: ReactNode;
  /** Right-aligned actions (buttons, selects). */
  actions?: ReactNode;
  /** Optional breadcrumb / back link rendered above the title. */
  breadcrumb?: ReactNode;
  className?: string;
}

/** Consistent page header: title + one-line subtitle on the left, actions right. */
export function PageHeader({
  title,
  subtitle,
  actions,
  breadcrumb,
  className = '',
}: PageHeaderProps) {
  return (
    <header className={`space-y-1.5 ${className}`}>
      {breadcrumb ? <div className="text-xs text-ink-500">{breadcrumb}</div> : null}
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h1 className="h-page truncate">{title}</h1>
          {subtitle ? (
            <p className="mt-0.5 text-sm text-ink-500 dark:text-ink-400 md:truncate">{subtitle}</p>
          ) : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
    </header>
  );
}
