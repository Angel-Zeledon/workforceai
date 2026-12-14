/**
 * Mobile navigation (spec 2.7, nav-personas): a 64px bottom tab bar under the
 * md breakpoint with four destinations (Home plus the persona's three groups)
 * and a "More" tab that opens a bottom sheet with every group of the sidebar,
 * under the same headings (plus whatever the shell puts in `sheetFooter`:
 * account links, language, sign out).
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useLocation } from 'react-router-dom';
import { Ellipsis, type LucideIcon } from 'lucide-react';
import { lockPageScroll } from '@/hooks/scrollLock';

const FOCUS_RING =
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-500';

export interface TabItem {
  key: string;
  label: string;
  icon: LucideIcon;
  /** Link target; items with neither `to` nor `onSelect` are left out. */
  to?: string;
  /** Action instead of a link (e.g. open the project picker). */
  onSelect?: () => void;
  active: boolean;
}

/** A headed list of destinations in the More sheet (a sidebar group). */
export interface TabGroup {
  key: string;
  label: string;
  items: readonly TabItem[];
}

export interface MobileTabBarProps {
  /** Up to four tabs shown in the bar. */
  tabs: readonly TabItem[];
  /** Destinations in the More sheet, without headings. */
  more?: readonly TabItem[];
  /** Destinations in the More sheet under headings (the sidebar groups). */
  moreGroups?: readonly TabGroup[];
  /** Extra sheet content below the destinations. */
  sheetFooter?: ReactNode;
}

export function MobileTabBar({ tabs, more = [], moreGroups = [], sheetFooter }: MobileTabBarProps) {
  const { t } = useTranslation('nav');
  const [sheetOpen, setSheetOpen] = useState(false);
  const moreRef = useRef<HTMLButtonElement>(null);
  const inTabs = (m: TabItem) => tabs.some((tab) => tab.active) && m.active;
  const moreActive = [...more, ...moreGroups.flatMap((g) => g.items)].some((m) => m.active && !inTabs(m));

  return (
    <>
      <nav
        aria-label={t('tabBar')}
        className="fixed inset-x-0 bottom-0 z-30 flex h-16 border-t border-[#ececef] bg-white pb-[env(safe-area-inset-bottom)] dark:border-ink-800 dark:bg-ink-900 md:hidden"
      >
        {tabs.map((tab) => {
          const cls = `${FOCUS_RING} flex min-w-0 flex-1 flex-col items-center justify-center gap-[3px] text-[11px] font-medium ${
            tab.active ? 'text-accent-600 dark:text-accent-400' : 'text-ink-500 dark:text-ink-400'
          }`;
          const inner = (
            <>
              <tab.icon size={20} strokeWidth={1.75} aria-hidden />
              <span className="max-w-full truncate px-1">{tab.label}</span>
            </>
          );
          if (tab.to)
            return (
              <Link key={tab.key} to={tab.to} aria-current={tab.active ? 'page' : undefined} className={cls}>
                {inner}
              </Link>
            );
          if (tab.onSelect)
            return (
              <button key={tab.key} type="button" onClick={tab.onSelect} className={cls}>
                {inner}
              </button>
            );
          return null;
        })}
        <button
          ref={moreRef}
          type="button"
          onClick={() => setSheetOpen(true)}
          aria-haspopup="dialog"
          aria-expanded={sheetOpen}
          className={`${FOCUS_RING} flex min-w-0 flex-1 flex-col items-center justify-center gap-[3px] text-[11px] font-medium ${
            moreActive ? 'text-accent-600 dark:text-accent-400' : 'text-ink-500 dark:text-ink-400'
          }`}
        >
          <Ellipsis size={20} strokeWidth={1.75} aria-hidden />
          <span>{t('more')}</span>
        </button>
      </nav>
      {sheetOpen && (
        <MoreSheet
          items={more}
          groups={moreGroups}
          onClose={() => {
            setSheetOpen(false);
            moreRef.current?.focus();
          }}
        >
          {sheetFooter}
        </MoreSheet>
      )}
    </>
  );
}

function MoreSheet({
  items,
  groups,
  onClose,
  children,
}: {
  items: readonly TabItem[];
  groups: readonly TabGroup[];
  onClose: () => void;
  children?: ReactNode;
}) {
  const { t } = useTranslation('nav');
  const panelRef = useRef<HTMLDivElement>(null);
  const { pathname, search } = useLocation();
  const first = useRef(true);

  // Close after navigating (skip the initial mount).
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    onClose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname, search]);

  // Escape closes, Tab is trapped, focus moves in on open, body scroll locks.
  useEffect(() => {
    const unlockScroll = lockPageScroll();
    panelRef.current?.querySelector<HTMLElement>('a[href], button')?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
        return;
      }
      if (e.key !== 'Tab' || !panelRef.current) return;
      const f = Array.from(panelRef.current.querySelectorAll<HTMLElement>('a[href], button, [role="radio"]'));
      if (f.length === 0) return;
      const firstEl = f[0]!;
      const lastEl = f[f.length - 1]!;
      if (e.shiftKey && document.activeElement === firstEl) {
        e.preventDefault();
        lastEl.focus();
      } else if (!e.shiftKey && document.activeElement === lastEl) {
        e.preventDefault();
        firstEl.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      unlockScroll();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="fixed inset-0 z-50 md:hidden" data-testid="more-sheet">
      <div className="absolute inset-0 bg-ink-950/45" onClick={onClose} aria-hidden data-testid="sheet-backdrop" />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={t('more')}
        className="absolute inset-x-0 bottom-0 max-h-[85vh] overflow-y-auto rounded-t-2xl border-t border-[#ececef] bg-white px-2.5 pb-[calc(20px+env(safe-area-inset-bottom))] pt-2 shadow-soft-3 dark:border-ink-800 dark:bg-ink-900"
      >
        <div aria-hidden className="mx-auto mb-2.5 mt-1 h-1 w-9 rounded bg-ink-200 dark:bg-ink-700" />
        {items.length > 0 && <SheetList items={items} onClose={onClose} />}
        {groups.map((g) => (
          <section key={g.key} aria-label={g.label} className="mt-1">
            <h2 className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
              {g.label}
            </h2>
            <SheetList items={g.items} onClose={onClose} />
          </section>
        ))}
        {children}
      </div>
    </div>
  );
}

function SheetList({ items, onClose }: { items: readonly TabItem[]; onClose: () => void }) {
  return (
    <ul>
      {items.map((item) => {
        const cls = `${FOCUS_RING} flex w-full items-center gap-3 rounded-[10px] p-3 text-left text-[14px] font-medium ${
          item.active
            ? 'bg-accent-50 text-accent-700 dark:bg-accent-500/15 dark:text-accent-400'
            : 'text-ink-700 hover:bg-ink-100 dark:text-ink-200 dark:hover:bg-ink-800'
        }`;
        const inner = (
          <>
            <item.icon size={19} strokeWidth={1.75} aria-hidden />
            {item.label}
          </>
        );
        if (item.to)
          return (
            <li key={item.key}>
              <Link to={item.to} aria-current={item.active ? 'page' : undefined} className={cls}>
                {inner}
              </Link>
            </li>
          );
        if (item.onSelect)
          return (
            <li key={item.key}>
              <button
                type="button"
                className={cls}
                onClick={() => {
                  onClose();
                  item.onSelect?.();
                }}
              >
                {inner}
              </button>
            </li>
          );
        return null;
      })}
    </ul>
  );
}
