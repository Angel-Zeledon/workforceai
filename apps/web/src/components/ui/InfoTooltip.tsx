import { CircleHelp } from 'lucide-react';
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { createPortal } from 'react-dom';

export interface InfoTooltipProps {
  /** Accessible name of the trigger button, e.g. "About n_estimators". */
  label: string;
  children: ReactNode;
  className?: string;
}

const GAP = 6;
const MARGIN = 8;
const CLOSE_DELAY_MS = 120;

/**
 * Small circled "?" that explains something in a popover.
 *
 * Mouse: opens on hover. Keyboard: opens on focus. Touch / pen: a tap toggles
 * (hover and focus emulation that browsers fire around a tap are ignored, so
 * the tap cannot open and immediately close it). Escape, blur, an outside tap,
 * scrolling and resizing close it. It flips above or below and clamps
 * horizontally to stay inside the viewport; the popover renders in a portal so
 * overflow-hidden ancestors never clip it.
 */
export function InfoTooltip({ label, children, className = '' }: InfoTooltipProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  /** pointerType of the press in flight; null when the interaction is not a pointer press. */
  const pressType = useRef<string | null>(null);

  const cancelClose = useCallback(() => {
    if (closeTimer.current) clearTimeout(closeTimer.current);
    closeTimer.current = null;
  }, []);
  const show = useCallback(() => {
    cancelClose();
    setOpen(true);
  }, [cancelClose]);
  const hide = useCallback(() => {
    cancelClose();
    setOpen(false);
    setPos(null);
  }, [cancelClose]);
  const hideSoon = useCallback(() => {
    cancelClose();
    closeTimer.current = setTimeout(hide, CLOSE_DELAY_MS);
  }, [cancelClose, hide]);

  useEffect(() => cancelClose, [cancelClose]);

  useLayoutEffect(() => {
    if (!open || !buttonRef.current || !tipRef.current) return;
    const b = buttonRef.current.getBoundingClientRect();
    const t = tipRef.current.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const below = b.bottom + GAP + t.height <= vh - MARGIN;
    const above = b.top - GAP - t.height >= MARGIN;
    const top = below || !above ? b.bottom + GAP : b.top - GAP - t.height;
    const centred = b.left + b.width / 2 - t.width / 2;
    const left = Math.max(MARGIN, Math.min(centred, vw - t.width - MARGIN));
    setPos({ top, left });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        // Do not let the same Escape also close a surrounding dialog.
        e.stopPropagation();
        hide();
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (buttonRef.current?.contains(target) || tipRef.current?.contains(target)) return;
      hide();
    };
    const onScroll = (e: Event) => {
      // Scrolling inside the tooltip itself must not dismiss it.
      if (e.target instanceof Node && tipRef.current?.contains(e.target)) return;
      hide();
    };
    document.addEventListener('keydown', onKey, true);
    document.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', hide);
    return () => {
      document.removeEventListener('keydown', onKey, true);
      document.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', hide);
    };
  }, [open, hide]);

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        aria-describedby={open ? id : undefined}
        onPointerEnter={(e) => {
          if (e.pointerType === 'mouse') show();
        }}
        onPointerLeave={(e) => {
          if (e.pointerType === 'mouse') hideSoon();
        }}
        onFocus={() => {
          // A focus caused by pressing the button is handled by the press;
          // only keyboard focus opens it here.
          if (pressType.current === null) show();
        }}
        onBlur={() => {
          pressType.current = null;
          hide();
        }}
        onPointerCancel={() => {
          pressType.current = null;
        }}
        onPointerUp={() => {
          // click follows pointerup in the same turn; clear afterwards so a
          // press that never becomes a click (dragged off) cannot linger.
          setTimeout(() => {
            pressType.current = null;
          }, 0);
        }}
        onPointerDown={(e) => {
          pressType.current = e.pointerType || 'mouse';
        }}
        onClick={() => {
          const type = pressType.current;
          pressType.current = null;
          if (type === null) return; // keyboard activation: focus already opened it
          if (type === 'mouse') show(); // hover normally opened it already
          else if (open) hide();
          else show();
        }}
        className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-ink-500 hover:text-ink-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:text-ink-400 dark:hover:text-ink-100 ${className}`}
      >
        <CircleHelp size={14} aria-hidden />
      </button>
      {open &&
        createPortal(
          <div
            ref={tipRef}
            id={id}
            role="tooltip"
            onPointerEnter={cancelClose}
            onPointerLeave={hideSoon}
            style={{
              position: 'fixed',
              top: pos?.top ?? 0,
              left: pos?.left ?? 0,
              visibility: pos ? 'visible' : 'hidden',
            }}
            className="z-50 max-h-[min(70vh,28rem)] w-max max-w-[min(320px,calc(100vw-16px))] overflow-y-auto rounded-lg border border-ink-200 bg-white p-3 text-left text-xs font-normal leading-relaxed text-ink-700 shadow-lg dark:border-ink-700 dark:bg-ink-900 dark:text-ink-200"
          >
            {children}
          </div>,
          document.body,
        )}
    </>
  );
}
