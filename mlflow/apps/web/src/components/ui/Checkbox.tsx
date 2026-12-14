import { Check } from 'lucide-react';

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  'aria-label'?: string;
  /** Id of an element that explains the box (e.g. why it is disabled). */
  'aria-describedby'?: string;
  className?: string;
}

export function Checkbox({
  checked,
  onChange,
  disabled,
  className = '',
  'aria-label': ariaLabel,
  'aria-describedby': ariaDescribedBy,
}: CheckboxProps) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={ariaLabel}
      aria-describedby={ariaDescribedBy}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-[5px] border-[1.5px] text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 focus-visible:ring-offset-2 dark:focus-visible:ring-offset-ink-950 disabled:cursor-not-allowed disabled:opacity-50 ${
        checked
          ? 'border-accent-600 bg-accent-600'
          : 'border-ink-300 bg-white dark:border-ink-600 dark:bg-ink-900'
      } ${className}`}
    >
      {checked ? <Check className="h-[11px] w-[11px]" strokeWidth={3} aria-hidden /> : null}
    </button>
  );
}
