import type { ReactNode } from 'react';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';

/**
 * A `<label>` that wraps its control and also carries a "?" after the text.
 * The "?" comes after the control in the DOM (so the label still points at the
 * control, not at the "?" button) and is moved up next to the text with CSS order.
 */
export function HelpLabel({
  help,
  label,
  className = '',
  children,
}: {
  help: HelpId;
  label: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <label className={`${className} flex flex-wrap items-center gap-x-1`}>
      <span className="order-1">{label}</span>
      <span className="order-3 block w-full">{children}</span>
      <span className="order-2">
        <HelpTip id={help} />
      </span>
    </label>
  );
}
