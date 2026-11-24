import type { ReactNode } from 'react';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

/**
 * A form `<label>` with its "?" beside it. The "?" sits next to the label, not
 * inside it, so it never becomes part of the field's accessible name.
 */
export function HelpLabel({
  htmlFor,
  help,
  children,
}: {
  htmlFor: string;
  help: HelpId;
  children: ReactNode;
}) {
  return (
    <div className="mb-1.5 flex items-center gap-1">
      <label className="field !mb-0" htmlFor={htmlFor}>
        {children}
      </label>
      <HelpTip id={help} />
    </div>
  );
}
