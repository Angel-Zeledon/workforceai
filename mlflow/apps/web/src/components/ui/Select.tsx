import type { SelectHTMLAttributes } from 'react';
import { ChevronDown } from 'lucide-react';

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

interface SelectBaseProps
  extends Omit<SelectHTMLAttributes<HTMLSelectElement>, 'onChange' | 'value'> {
  options: SelectOption[];
  value: string;
  onChange: (value: string) => void;
}

/**
 * A select must have an accessible name: an `aria-label`, an
 * `aria-labelledby`, or an `id` that a `<label htmlFor>` points at.
 */
type SelectLabelProps =
  | { 'aria-label': string }
  | { 'aria-labelledby': string }
  | { id: string };

export type SelectProps = SelectBaseProps & SelectLabelProps;

export function Select({ options, value, onChange, className = '', ...rest }: SelectProps) {
  return (
    <div className={`relative ${className}`}>
      <select
        {...rest}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full appearance-none rounded-lg border border-ink-200 bg-white py-1.5 pl-2.5 pr-8 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 disabled:cursor-not-allowed disabled:opacity-50 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value} disabled={o.disabled}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown
        className="pointer-events-none absolute right-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-500 dark:text-ink-400"
        aria-hidden
      />
    </div>
  );
}
