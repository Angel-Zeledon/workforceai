import type { ReactNode } from 'react';

/**
 * Heading of a section that lives inside a hub page (Settings): an h2 with a
 * short description and an optional action. The page-level `PageHeader`
 * (h1, breadcrumb) belongs to the hub, not to its sections.
 */
export function SectionHeader({
  title,
  description,
  action,
  id,
  help,
}: {
  title: ReactNode;
  description?: ReactNode;
  action?: ReactNode;
  id?: string;
  /** A `<HelpTip>` shown beside the heading (a sibling, so the heading's name is unchanged). */
  help?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
      <div className="min-w-0 flex-[1_1_280px]">
        <div className="flex items-center gap-1.5">
          <h2 id={id} className="h-section">
            {title}
          </h2>
          {help}
        </div>
        {description ? <p className="mt-0.5 text-sm text-ink-500 dark:text-ink-400">{description}</p> : null}
      </div>
      {action ? <div className="flex flex-wrap items-center gap-2">{action}</div> : null}
    </header>
  );
}
