import { useEffect, useId, useRef, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { lockPageScroll } from '@/hooks/scrollLock';

/**
 * Modal dialog primitive. Used for "create X" and "edit Y" flows
 * across the app — keeps the page layout clean (no always-visible
 * side panels eating viewport space).
 *
 * Conventions:
 *   - Full-screen on phones (below sm), centered card from sm up; max-w-lg by default; pass `size="md"` / `"lg"` to widen
 *   - Backdrop click + Escape close. With stacked dialogs only the topmost
 *     one reacts to Escape and owns the Tab trap.
 *   - Focus moves into the dialog on open (`initialFocusRef`, then the first
 *     `[autofocus]` / `[data-autofocus]` element, then the first form control
 *     or button, then the panel itself), Tab / Shift+Tab cycle inside it, and
 *     focus returns to the element that was focused before it opened.
 *   - The panel is the `role="dialog"` element, named by the title and
 *     described by `description` (ids from `useId`, so nesting is safe).
 *   - Portal'd to <body> so the layout's overflow rules don't clip it
 *   - Panel is hard-capped to the viewport (max-h: calc(100vh - 3rem)) and
 *     is a flex column, so the body can `flex-1 overflow-hidden` for
 *     internally-scrolling EDA / table content without spilling off-screen.
 */
export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  description?: ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl' | 'full';
  /**
   * Optional footer (typically buttons). If omitted, the dialog has no
   * footer — useful when the body itself contains a form with its own
   * submit button.
   */
  footer?: ReactNode;
  /**
   * Pass `true` for content that owns its own padding + layout (eg. a
   * split-pane EDA viewer). Default `false` keeps the px-6/py-5 wrapper
   * that "create X" forms want.
   */
  noBodyPadding?: boolean;
  /** Element to focus when the dialog opens (overrides the default pick). */
  initialFocusRef?: RefObject<HTMLElement | null>;
  children: ReactNode;
}

const sizeClass = {
  sm: 'max-w-md',
  md: 'max-w-lg',
  lg: 'max-w-2xl',
  xl: 'max-w-5xl',
  full: 'max-w-7xl',
};

const FOCUSABLE = [
  'a[href]',
  'area[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  'iframe',
  '[contenteditable="true"]',
  '[tabindex]:not([tabindex="-1"])',
].join(',');

const INITIAL = [
  'input:not([disabled]):not([type="hidden"])',
  'textarea:not([disabled])',
  'select:not([disabled])',
  'button:not([disabled]):not([data-dialog-close]):not([data-tooltip-trigger])',
].join(',');

function isVisible(el: HTMLElement): boolean {
  if (el.hidden || el.closest('[hidden],[inert],[aria-hidden="true"]')) return false;
  const style = window.getComputedStyle(el);
  return style.display !== 'none' && style.visibility !== 'hidden';
}

/** Tabbable descendants of `root`, in DOM order. */
function tabbables(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => el.tabIndex >= 0 && isVisible(el),
  );
}

/** Open dialogs, innermost last. Only the last one handles Escape / Tab. */
const dialogStack: symbol[] = [];

export function Dialog({
  open,
  onClose,
  title,
  description,
  size = 'md',
  footer,
  noBodyPadding = false,
  initialFocusRef,
  children,
}: DialogProps) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  // Latest onClose / initialFocusRef without re-running the open effect on
  // every parent render (inline `onClose={() => ...}` changes identity, and
  // re-running would steal focus back to the first field while typing).
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const initialFocusRefRef = useRef(initialFocusRef);
  initialFocusRefRef.current = initialFocusRef;

  useEffect(() => {
    if (!open) return;
    const token = Symbol('dialog');
    dialogStack.push(token);
    const isTop = () => dialogStack[dialogStack.length - 1] === token;
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;

    const unlockScroll = lockPageScroll();

    const panel = ref.current;
    if (panel && !panel.contains(document.activeElement)) {
      const target =
        initialFocusRefRef.current?.current ??
        panel.querySelector<HTMLElement>('[autofocus],[data-autofocus]') ??
        Array.from(panel.querySelectorAll<HTMLElement>(INITIAL)).find(isVisible) ??
        panel;
      target.focus();
    }

    const onKey = (e: KeyboardEvent) => {
      if (!isTop() || !panel) return;
      if (e.key === 'Escape') {
        if (e.defaultPrevented) return;
        e.preventDefault();
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const items = tabbables(panel);
      if (items.length === 0) {
        e.preventDefault();
        panel.focus();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      const inside = active instanceof Node && panel.contains(active);
      if (e.shiftKey) {
        if (!inside || active === first || active === panel) {
          e.preventDefault();
          last.focus();
        }
      } else if (!inside || active === last) {
        e.preventDefault();
        first.focus();
      }
    };
    // Focus that escapes the panel (a click on the page behind the overlay
    // is impossible, but programmatic focus or a portal can) is pulled back.
    const onFocusIn = (e: FocusEvent) => {
      if (!isTop() || !panel) return;
      const target = e.target;
      if (target instanceof Node && !panel.contains(target) && !isInOtherDialog(target)) {
        panel.focus();
      }
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('focusin', onFocusIn);

    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('focusin', onFocusIn);
      const i = dialogStack.indexOf(token);
      if (i >= 0) dialogStack.splice(i, 1);
      unlockScroll();
      if (opener && opener.isConnected) opener.focus();
    };
  }, [open]);

  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center sm:p-6">
      {/* Backdrop */}
      <div
        className="fixed inset-0 bg-ink-950/30 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden
      />

      {/* Panel — hard-bounded to viewport, flex column so body can fill+scroll */}
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
        data-dialog-panel
        className={`relative w-full ${sizeClass[size]} flex flex-col bg-white focus:outline-none dark:bg-ink-900 max-sm:h-[100dvh] max-sm:max-w-none max-sm:pt-[env(safe-area-inset-top)] sm:rounded-xl sm:border sm:border-ink-200 sm:shadow-soft-3 sm:max-h-[calc(100vh-3rem)] sm:dark:border-ink-800`}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 px-4 sm:px-6 pt-5 pb-3 border-b border-ink-100 dark:border-ink-800 shrink-0">
          <div className="min-w-0 flex-1">
            <h2 id={titleId} className="text-base font-semibold text-ink-900 dark:text-ink-50">
              {title}
            </h2>
            {description && (
              <p id={descriptionId} className="mt-1 text-sm text-ink-500 dark:text-ink-400">
                {description}
              </p>
            )}
          </div>
          <button
            type="button"
            data-dialog-close
            onClick={onClose}
            aria-label={t('dialog.close')}
            className="text-ink-500 hover:text-ink-900 dark:text-ink-400 dark:hover:text-ink-50 hover:bg-ink-100 dark:hover:bg-ink-800 transition-colors -mt-2 -mr-2 sm:-mt-1 sm:-mr-1 inline-flex h-11 w-11 items-center justify-center sm:h-auto sm:w-auto sm:p-1 rounded-md"
          >
            <X size={18} aria-hidden />
          </button>
        </div>

        {/* Body — flex column with min-h-0 so a child with `flex-1 min-h-0`
            inherits a real height and can install its own overflow:auto.
            When noBodyPadding=true, we also become a flex container so the
            child doesn't have to rely on `h-full` (which resolves to 0 if the
            parent's height comes from flex sizing — a real Chrome quirk). */}
        <div
          className={`flex-1 min-h-0 ${
            noBodyPadding ? 'flex flex-col' : 'px-4 py-4 sm:px-6 sm:py-5 overflow-y-auto'
          }`}
        >
          {children}
        </div>

        {/* Footer (optional) */}
        {footer && (
          <div className="px-4 sm:px-6 py-3 sm:py-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] border-t border-ink-100 dark:border-ink-800 bg-ink-50 dark:bg-ink-950/40 sm:rounded-b-xl flex flex-wrap items-center justify-end gap-2 shrink-0">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}

/**
 * Popovers that portal to <body> (InfoTooltip, menus) or another dialog's
 * panel are allowed to take focus without being pulled back.
 */
function isInOtherDialog(node: Node): boolean {
  const el = node instanceof HTMLElement ? node : node.parentElement;
  return !!el?.closest('[data-dialog-panel],[role="dialog"],[role="tooltip"],[role="menu"],[role="listbox"]');
}
