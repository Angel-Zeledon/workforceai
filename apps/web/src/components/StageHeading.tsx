/** Title of a pipeline step: what it is, in one line, and its own controls. */
import type { ReactNode } from 'react';

export function StageHeading({
  id,
  title,
  lead,
  children,
}: {
  id: string;
  title: ReactNode;
  lead: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h2
          id={id}
          tabIndex={-1}
          data-stage-heading
          className="text-[17px] font-semibold text-ink-900 focus:outline-none dark:text-ink-50"
        >
          {title}
        </h2>
        <p className="mt-0.5 text-[13px] text-ink-600 dark:text-ink-300">{lead}</p>
      </div>
      {children}
    </div>
  );
}
