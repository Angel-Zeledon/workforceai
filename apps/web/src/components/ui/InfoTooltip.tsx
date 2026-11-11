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
 * Small circled "?" that explains something in a popover. Opens on hover and
 * keyboard focus, toggles on tap, closes on Escape / blur / outside tap, and
 * flips above or below (and clamps horizontally) to stay inside the viewport.
 * The popover renders in a portal so scrolling or overflow-hidden ancestors
 * never clip it.
 */
export function InfoTooltip({ label, children, className = '' }: InfoTooltipProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastPointer = useRef<string>('mouse');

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
      if (e.key === 'Escape') hide();
    };
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (buttonRef.current?.contains(target) || tipRef.current?.contains(target)) return;
      hide();
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointerDown);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointerDown);
    };
  }, [open, hide]);

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        aria-describedby={open ? id : undefined}
        onMouseEnter={show}
        onMouseLeave={hideSoon}
        onFocus={show}
        onBlur={hide}
        onPointerDown={(e) => {
          lastPointer.current = e.pointerType;
        }}
        onClick={() => {
          // Mouse hover already opened it; only touch needs click to toggle.
          if (lastPointer.current === 'touch' || lastPointer.current === 'pen') {
            if (open) hide();
            else show();
          }
        }}
        className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-ink-400 hover:text-ink-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 dark:hover:text-ink-200 ${className}`}
      >
        <CircleHelp size={14} aria-hidden />
      </button>
      {open &&
        createPortal(
          <div
            ref={tipRef}
            id={id}
            role="tooltip"
            onMouseEnter={cancelClose}
            onMouseLeave={hideSoon}
            style={{
              position: 'fixed',
              top: pos?.top ?? 0,
              left: pos?.left ?? 0,
              visibility: pos ? 'visible' : 'hidden',
            }}
            className="z-50 w-max max-w-[min(320px,calc(100vw-16px))] rounded-lg border border-ink-200 bg-white p-3 text-left text-xs font-normal leading-relaxed text-ink-700 shadow-lg dark:border-ink-700 dark:bg-ink-900 dark:text-ink-200"
          >
            {children}
          </div>,
          document.body,
        )}
    </>
  );
}
