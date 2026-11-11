import type { ReactNode } from 'react';
export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  disabled?: boolean;
  /** Tooltip, typically explaining why an option is disabled. */
  title?: string;
}

export interface SegmentedControlProps<T extends string> {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  'aria-label'?: string;
  className?: string;
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  className = '',
  'aria-label': ariaLabel,
}: SegmentedControlProps<T>) {
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={`flex rounded-[9px] bg-ink-100 p-[3px] text-[12.5px] dark:bg-ink-800 ${className}`}
    >
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={o.disabled}
            title={o.title}
            onClick={() => onChange(o.value)}
            className={`flex-1 rounded-[7px] px-3 py-[5px] text-center transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
              on
                ? 'bg-white font-medium text-ink-900 shadow-[0_1px_2px_rgba(0,0,0,0.08)] dark:bg-ink-700 dark:text-ink-50'
                : 'text-ink-500 hover:text-ink-800 dark:text-ink-400 dark:hover:text-ink-100'
            }`}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}
