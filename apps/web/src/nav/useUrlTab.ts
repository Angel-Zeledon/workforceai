/**
 * `useUrlTab()`: page tabs synced to `?tab=` (spec 2.1 rule 6: sub-views are
 * tabs in the URL, so they can be linked and survive reload). The default tab
 * keeps the URL clean (no param). Unknown or disabled values fall back to it.
 */
import { useCallback, useId } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { TabItem, TabsProps } from '@/components/ui/Tabs';

export interface UseUrlTabOptions<T extends string> {
  tabs: readonly TabItem<T>[];
  /** Tab shown without a param; defaults to the first enabled tab. */
  defaultValue?: T;
  /** Search param name (default `tab`). */
  param?: string;
  /** Accessible name of the tab list. */
  'aria-label'?: string;
}

export interface UrlTab<T extends string> {
  value: T;
  /** Switches tab (replaces the history entry: arrow keys must not flood history). */
  setValue: (value: T) => void;
  /** Spread on `<Tabs />` (no children) in `PageHeader`'s `tabs` slot. */
  tabsProps: TabsProps<T>;
  /** Spread on the element that wraps the active panel. */
  panelProps: { role: 'tabpanel'; id: string; 'aria-labelledby': string };
  /** `?tab=` link to a tab of this page (for "Open compare" style links). */
  hrefFor: (value: T) => string;
}

export function useUrlTab<T extends string>({
  tabs,
  defaultValue,
  param = 'tab',
  'aria-label': ariaLabel,
}: UseUrlTabOptions<T>): UrlTab<T> {
  const [params, setParams] = useSearchParams();
  const idBase = useId();
  const fallback = defaultValue ?? tabs.find((t) => !t.disabled)?.value ?? tabs[0]!.value;
  const raw = params.get(param);
  const value = tabs.find((t) => t.value === raw && !t.disabled)?.value ?? fallback;

  const build = useCallback(
    (prev: URLSearchParams, v: T) => {
      const next = new URLSearchParams(prev);
      if (v === fallback) next.delete(param);
      else next.set(param, v);
      return next;
    },
    [fallback, param],
  );

  const setValue = useCallback(
    (v: T) => setParams((prev) => build(prev, v), { replace: true }),
    [setParams, build],
  );

  const hrefFor = useCallback(
    (v: T) => {
      const qs = build(params, v).toString();
      return qs ? `?${qs}` : '?';
    },
    [build, params],
  );

  return {
    value,
    setValue,
    tabsProps: { tabs: [...tabs], value, onChange: setValue, idBase, 'aria-label': ariaLabel },
    panelProps: { role: 'tabpanel', id: `${idBase}-panel`, 'aria-labelledby': `${idBase}-tab-${value}` },
    hrefFor,
  };
}
