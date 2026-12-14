import { useId, type ReactNode } from 'react';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';

export interface HelpFieldProps {
  label: ReactNode;
  /** The "?" shown next to the label, never inside it. */
  help: HelpId;
  /** Small text under the control. */
  hint?: ReactNode;
  className?: string;
  /** Gets the id the label points at. */
  children: (id: string) => ReactNode;
}

/** A labelled control with its "?" beside the label: clicking the "?" never moves focus into the control. */
export function HelpField({ label, help, hint, className = '', children }: HelpFieldProps) {
  const id = useId();
  return (
    <div className={`block text-sm ${className}`}>
      <div className="flex items-center gap-1">
        <label htmlFor={id}>{label}</label>
        <HelpTip id={help} />
      </div>
      <div className="mt-1">{children(id)}</div>
      {hint ? <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{hint}</p> : null}
    </div>
  );
}
