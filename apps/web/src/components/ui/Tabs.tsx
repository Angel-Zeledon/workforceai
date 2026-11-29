import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';

export interface TabItem<T extends string> {
  value: T;
  label: ReactNode;
  /** Small count / badge rendered after the label. */
  badge?: ReactNode;
  disabled?: boolean;
}

export interface TabsProps<T extends string> {
  tabs: TabItem<T>[];
  value: T;
  onChange: (value: T) => void;
  'aria-label'?: string;
  className?: string;
  /** Panel content for the active tab. */
  children?: ReactNode;
  /**
   * Id prefix shared with a panel rendered elsewhere (`useUrlTab`): the
   * panel must be `id="<idBase>-panel"`, `aria-labelledby="<idBase>-tab-<value>"`.
   */
  idBase?: string;
}

/**
 * Underline tabs (role=tablist) with a single rendered panel. Arrow keys,
 * Home and End move between tabs (automatic activation).
 */
export function Tabs<T extends string>({
  tabs,
  value,
  onChange,
  'aria-label': ariaLabel,
  className = '',
  children,
  idBase,
}: TabsProps<T>) {
  const generated = useId();
  const uid = idBase ?? generated;
  const hasPanel = children !== undefined || idBase !== undefined;
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const listRef = useRef<HTMLDivElement | null>(null);
  // Tabs that do not fit scroll; a fade at the cut edge says there is more.
  const [more, setMore] = useState({ left: false, right: false });
  const measure = useCallback(() => {
    const el = listRef.current;
    if (!el) return;
    const left = el.scrollLeft > 1;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
    setMore((m) => (m.left === left && m.right === right ? m : { left, right }));
  }, []);
  useEffect(() => {
    measure();
    const el = listRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [measure, tabs.length]);
  useEffect(() => {
    // Keep the selected tab in view (not smooth: no motion to prefer-reduce).
    const i = tabs.findIndex((t) => t.value === value);
    refs.current[i]?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
  }, [value, tabs]);
  const enabled = tabs.map((t, i) => (t.disabled ? -1 : i)).filter((i) => i >= 0);

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const pos = enabled.indexOf(i);
    let next: number | undefined;
    if (e.key === 'ArrowRight') next = enabled[(pos + 1) % enabled.length];
    else if (e.key === 'ArrowLeft') next = enabled[(pos - 1 + enabled.length) % enabled.length];
    else if (e.key === 'Home') next = enabled[0];
    else if (e.key === 'End') next = enabled[enabled.length - 1];
    if (next === undefined) return;
    e.preventDefault();
    refs.current[next]?.focus();
    onChange(tabs[next]!.value);
  };

  return (
    <div className={className}>
      <div className="relative">
      <div
        ref={listRef}
        onScroll={measure}
        role="tablist"
        aria-label={ariaLabel}
        className="flex gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden border-b border-[#ececef] dark:border-ink-800"
      >
        {tabs.map((t, i) => {
          const selected = t.value === value;
          return (
            <button
              key={t.value}
              ref={(el) => {
                refs.current[i] = el;
              }}
              type="button"
              role="tab"
              id={`${uid}-tab-${t.value}`}
              aria-selected={selected}
              aria-controls={hasPanel ? `${uid}-panel` : undefined}
              tabIndex={selected ? 0 : -1}
              disabled={t.disabled}
              onClick={() => onChange(t.value)}
              onKeyDown={(e) => onKeyDown(e, i)}
              className={`shrink-0 -mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-[13.5px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:opacity-50 ${
                selected
                  ? 'border-accent-600 text-accent-700 dark:border-accent-400 dark:text-accent-400'
                  : 'border-transparent text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50'
              }`}
            >
              {t.label}
              {t.badge !== undefined && t.badge !== null ? (
                <span className="rounded-full bg-ink-100 px-1.5 text-[11px] text-ink-600 dark:bg-ink-800 dark:text-ink-300">
                  {t.badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>
      {more.left ? (
        <span
          aria-hidden
          data-testid="tabs-fade-left"
          className="pointer-events-none absolute inset-y-0 left-0 w-8 bg-gradient-to-r from-[#f7f7f8] to-transparent dark:from-ink-950"
        />
      ) : null}
      {more.right ? (
        <span
          aria-hidden
          data-testid="tabs-fade-right"
          className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-[#f7f7f8] to-transparent dark:from-ink-950"
        />
      ) : null}
      </div>
      {children !== undefined ? (
        <div
          role="tabpanel"
          id={`${uid}-panel`}
          aria-labelledby={`${uid}-tab-${value}`}
          className="pt-4"
        >
          {children}
        </div>
      ) : null}
    </div>
  );
}
