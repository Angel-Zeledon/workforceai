import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ComponentType,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import { ChevronDown, MoreHorizontal } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link, type To } from 'react-router-dom';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { buttonClass, type ButtonVariant } from '@/components/ui/buttonStyles';

/** Confirmation asked before a menu action runs (destructive actions). */
export interface MenuConfirm {
  title: ReactNode;
  body?: ReactNode;
  confirmLabel: string;
}

/** One clickable entry. Give `to` (a link) or `onSelect` (an action). */
export interface MenuAction {
  type?: 'action';
  label: string;
  icon?: ComponentType<{ className?: string }>;
  onSelect?: () => void;
  to?: To;
  disabled?: boolean;
  /** Red, always rendered last (after a separator). */
  destructive?: boolean;
  /** Muted text on the right (a shortcut, a count). */
  hint?: string;
  /** Ask first; `onSelect` runs on confirm. */
  confirm?: MenuConfirm;
}

export interface MenuSeparator {
  type: 'separator';
}

/** Starts a labelled group (until the next heading or separator). */
export interface MenuHeading {
  type: 'heading';
  label: string;
}

export type MenuEntry = MenuAction | MenuSeparator | MenuHeading;

interface MenuSection {
  heading?: string;
  items: MenuAction[];
}


/** Splits entries into sections; destructive actions move to a last section. */
function menuSections(entries: readonly MenuEntry[]): MenuSection[] {
  const sections: MenuSection[] = [{ items: [] }];
  const danger: MenuAction[] = [];
  for (const e of entries) {
    if (e.type === 'separator') sections.push({ items: [] });
    else if (e.type === 'heading') sections.push({ heading: e.label, items: [] });
    else if (e.destructive) danger.push(e);
    else sections[sections.length - 1]!.items.push(e);
  }
  if (danger.length) sections.push({ items: danger });
  return sections.filter((s) => s.items.length > 0);
}

export interface OverflowMenuProps {
  items: readonly MenuEntry[];
  /** Trigger text. Without it the trigger is an icon-only "..." button. */
  label?: string;
  /** Icon before the trigger text. */
  icon?: ComponentType<{ className?: string }>;
  /** Trigger style when it has a label. */
  variant?: ButtonVariant;
  /** Accessible name of the icon-only trigger (default "More actions"). */
  'aria-label'?: string;
  /** Menu edge aligned with the trigger. */
  align?: 'start' | 'end';
  className?: string;
}

/**
 * Accessible menu button (WAI-ARIA menu pattern): Enter / Space / ArrowDown
 * open it on the first item, ArrowUp on the last; arrows, Home, End and
 * typeahead move between items; Escape closes and returns focus to the
 * trigger; Tab and outside clicks close it.
 */
export function OverflowMenu({
  items,
  label,
  icon: Icon,
  variant = 'secondary',
  'aria-label': ariaLabel,
  align = 'end',
  className = '',
}: OverflowMenuProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState<MenuAction | null>(null);
  const uid = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const itemRefs = useRef<Array<HTMLElement | null>>([]);
  const initialFocus = useRef<'first' | 'last'>('first');

  const sections = useMemo(() => menuSections(items), [items]);
  const actions = useMemo(() => sections.flatMap((s) => s.items), [sections]);
  const enabled = actions.map((a, i) => (a.disabled ? -1 : i)).filter((i) => i >= 0);

  useEffect(() => {
    if (!open) return;
    const target = initialFocus.current === 'first' ? enabled[0] : enabled[enabled.length - 1];
    if (target !== undefined) itemRefs.current[target]?.focus();
    else menuRef.current?.focus();
    // Only on open: later item changes must not steal focus.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (menuRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  if (actions.length === 0) return null;

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) triggerRef.current?.focus();
  };

  const openAt = (where: 'first' | 'last') => {
    initialFocus.current = where;
    setOpen(true);
  };

  const onTriggerKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      openAt('first');
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      openAt('last');
    }
  };

  const onMenuKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const current = itemRefs.current.findIndex((el) => el === document.activeElement);
    const pos = enabled.indexOf(current);
    const n = enabled.length;
    let next: number | undefined;
    if (e.key === 'ArrowDown') next = enabled[pos < 0 ? 0 : (pos + 1) % n];
    else if (e.key === 'ArrowUp') next = enabled[pos < 0 ? n - 1 : (pos - 1 + n) % n];
    else if (e.key === 'Home') next = enabled[0];
    else if (e.key === 'End') next = enabled[n - 1];
    else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close(true);
      return;
    } else if (e.key === 'Tab') {
      setOpen(false);
      return;
    } else if (e.key.length === 1 && /\S/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const ch = e.key.toLowerCase();
      for (let k = 1; k <= n; k++) {
        const i = enabled[(Math.max(pos, -1) + k + n) % n]!;
        if (actions[i]!.label.toLowerCase().startsWith(ch)) {
          next = i;
          break;
        }
      }
    }
    if (next === undefined) return;
    e.preventDefault();
    itemRefs.current[next]?.focus();
  };

  const activate = (a: MenuAction) => {
    if (a.disabled) return;
    close(true);
    if (a.confirm) setConfirming(a);
    else a.onSelect?.();
  };

  const itemClass = (a: MenuAction) =>
    [
      'flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-[13px] focus:outline-none',
      a.destructive
        ? 'text-danger-600 dark:text-danger-400'
        : 'text-ink-700 dark:text-ink-200',
      a.disabled
        ? 'cursor-not-allowed opacity-50'
        : 'hover:bg-ink-100 focus:bg-ink-100 dark:hover:bg-ink-800 dark:focus:bg-ink-800',
    ].join(' ');

  const content = (a: MenuAction) => (
    <>
      {a.icon ? <a.icon className="h-4 w-4 shrink-0" /> : null}
      <span className="min-w-0 flex-1 truncate">{a.label}</span>
      {a.hint ? <span className="ml-auto text-[11.5px] text-ink-400">{a.hint}</span> : null}
    </>
  );

  let idx = -1;
  const renderItem = (a: MenuAction) => {
    const i = ++idx;
    const ref = (el: HTMLElement | null) => {
      itemRefs.current[i] = el;
    };
    if (a.to && !a.disabled) {
      return (
        <Link
          key={i}
          ref={ref}
          to={a.to}
          role="menuitem"
          tabIndex={-1}
          className={itemClass(a)}
          onClick={() => {
            setOpen(false);
            a.onSelect?.();
          }}
          onKeyDown={(e) => {
            if (e.key === ' ') {
              e.preventDefault();
              e.currentTarget.click();
            }
          }}
        >
          {content(a)}
        </Link>
      );
    }
    return (
      <button
        key={i}
        ref={ref}
        type="button"
        role="menuitem"
        tabIndex={-1}
        aria-disabled={a.disabled || undefined}
        className={itemClass(a)}
        onClick={() => activate(a)}
      >
        {content(a)}
      </button>
    );
  };

  const triggerId = `${uid}-trigger`;
  const menuId = `${uid}-menu`;
  const confirm = confirming?.confirm;

  return (
    <div className={`relative inline-flex ${className}`}>
      <button
        ref={triggerRef}
        id={triggerId}
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={label ? undefined : (ariaLabel ?? t('core.moreActions', { ns: 'nav' }))}
        className={label ? buttonClass(variant) : buttonClass('secondary', 'h-[34px] w-[34px] !px-0')}
        onClick={() => (open ? setOpen(false) : openAt('first'))}
        onKeyDown={onTriggerKeyDown}
      >
        {label ? (
          <>
            {Icon ? <Icon className="h-4 w-4 shrink-0" /> : null}
            {label}
            <ChevronDown aria-hidden className="h-4 w-4 shrink-0 opacity-70" />
          </>
        ) : (
          <MoreHorizontal aria-hidden className="h-4 w-4" />
        )}
      </button>
      {open ? (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-labelledby={triggerId}
          tabIndex={-1}
          onKeyDown={onMenuKeyDown}
          className={`absolute top-full z-40 mt-1.5 min-w-[220px] max-w-[calc(100vw-2rem)] rounded-xl border border-[#ececef] bg-white p-1.5 shadow-lg focus:outline-none dark:border-ink-800 dark:bg-ink-900 ${
            align === 'end' ? 'right-0' : 'left-0'
          }`}
        >
          {sections.map((s, si) => {
            const headingId = `${uid}-group-${si}`;
            return (
              <div key={si}>
                {si > 0 ? (
                  <div role="separator" className="mx-0.5 my-1.5 border-t border-[#ececef] dark:border-ink-800" />
                ) : null}
                {s.heading ? (
                  <div role="group" aria-labelledby={headingId}>
                    <div
                      id={headingId}
                      className="px-2.5 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wider text-ink-400"
                    >
                      {s.heading}
                    </div>
                    {s.items.map(renderItem)}
                  </div>
                ) : (
                  s.items.map(renderItem)
                )}
              </div>
            );
          })}
        </div>
      ) : null}
      {confirm ? (
        <Dialog
          open
          size="sm"
          onClose={() => setConfirming(null)}
          title={confirm.title}
          footer={
            <>
              <Button onClick={() => setConfirming(null)}>{t('actions.cancel')}</Button>
              <button
                type="button"
                className={confirming.destructive ? 'btn-danger' : buttonClass('primary')}
                onClick={() => {
                  const a = confirming;
                  setConfirming(null);
                  a.onSelect?.();
                }}
              >
                {confirm.confirmLabel}
              </button>
            </>
          }
        >
          {confirm.body ?? null}
        </Dialog>
      ) : null}
    </div>
  );
}
