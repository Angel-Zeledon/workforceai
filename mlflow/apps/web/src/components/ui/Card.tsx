import type { ReactNode } from 'react';

export interface CardProps {
  /** Header content (title, actions). Omit for a body-only card. */
  header?: ReactNode;
  children?: ReactNode;
  className?: string;
}

export function Card({ header, children, className = '' }: CardProps) {
  return (
    <section
      className={`rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900 ${className}`}
    >
      {header ? (
        <header
          data-slot="header"
          className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 px-3.5 py-3 text-sm font-semibold text-ink-900 dark:text-ink-50"
        >
          {header}
        </header>
      ) : null}
      <div
        data-slot="body"
        className={`px-3.5 py-3 ${header ? 'border-t border-[#f1f1f3] dark:border-ink-800' : ''}`}
      >
        {children}
      </div>
    </section>
  );
}
