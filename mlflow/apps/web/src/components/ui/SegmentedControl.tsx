import { useRef, type KeyboardEvent, type ReactNode } from 'react';

export interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  disabled?: boolean;
  /** Tooltip, typically explaining why an option is disabled. */
  title?: string;
  /** Accessible name; required in practice when `label` is an icon. */
  ariaLabel?: string;
}

export interface SegmentedControlProps<T extends string> {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  'aria-label'?: string;
  className?: string;
  /** Extra classes for each option button (e.g. `shrink-0` for scrolling rows). */
  buttonClassName?: string;
}

export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  className = '',
  buttonClassName = '',
  'aria-label': ariaLabel,
}: SegmentedControlProps<T>) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const enabled = options.map((o, i) => (o.disabled ? -1 : i)).filter((i) => i >= 0);
  const selectedIdx = options.findIndex((o) => o.value === value && !o.disabled);
  const tabbable = selectedIdx >= 0 ? selectedIdx : (enabled[0] ?? -1);

  const move = (from: number, key: string): number | null => {
    if (enabled.length === 0) return null;
    const pos = enabled.indexOf(from);
    switch (key) {
      case 'ArrowRight':
      case 'ArrowDown':
        return enabled[(pos + 1) % enabled.length] ?? null;
      case 'ArrowLeft':
      case 'ArrowUp':
        return enabled[(pos - 1 + enabled.length) % enabled.length] ?? null;
      case 'Home':
        return enabled[0] ?? null;
      case 'End':
        return enabled[enabled.length - 1] ?? null;
      default:
        return null;
    }
  };

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const next = move(i, e.key);
    if (next === null) return;
    e.preventDefault();
    refs.current[next]?.focus();
    const opt = options[next];
    if (opt && opt.value !== value) onChange(opt.value);
  };

  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={`flex rounded-[9px] bg-ink-100 p-[3px] text-[12.5px] dark:bg-ink-800 ${className}`}
    >
      {options.map((o, i) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="radio"
            aria-checked={on}
            aria-disabled={o.disabled || undefined}
            tabIndex={i === tabbable ? 0 : -1}
            title={o.title}
            aria-label={o.ariaLabel ?? (typeof o.label === 'string' ? undefined : o.title)}
            onClick={() => {
              if (!o.disabled) onChange(o.value);
            }}
            onKeyDown={(e) => onKeyDown(e, i)}
            className={`${buttonClassName} flex-1 rounded-[7px] px-3 py-[5px] text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-500 ${
              o.disabled ? 'cursor-not-allowed opacity-50' : ''
            } ${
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
