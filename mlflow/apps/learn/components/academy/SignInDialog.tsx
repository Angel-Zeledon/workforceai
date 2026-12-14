'use client';

/**
 * Sign-in dialog around EmailCodeForm (name + email, then a 6-digit code).
 * Mounted once in the header and opened from anywhere with `openSignIn()`.
 * The certification exam page shows the same form inline instead.
 */
import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { X } from 'lucide-react';

import { EmailCodeForm } from '@/components/academy/EmailCodeForm';
import { onOpenSignIn } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { localeFromPath } from '@/lib/i18n';

export function SignInDialog() {
  const locale = localeFromPath(usePathname());
  const a = ta(locale);
  const titleId = `${useId()}-title`;
  const [open, setOpen] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);
  const restoreRef = useRef<HTMLElement | null>(null);

  useEffect(
    () =>
      onOpenSignIn(() => {
        restoreRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setOpen(true);
      }),
    [],
  );

  const close = useCallback(() => {
    setOpen(false);
    const el = restoreRef.current;
    restoreRef.current = null;
    window.setTimeout(() => el?.focus(), 0);
  }, []);

  useEffect(() => {
    if (!open) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = prev;
    };
  }, [open]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Escape') {
      e.stopPropagation();
      close();
      return;
    }
    if (e.key !== 'Tab' || !dialogRef.current) return;
    const items = Array.from(
      dialogRef.current.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'),
    );
    if (!items.length) return;
    const first = items[0];
    const last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center p-0 sm:items-center sm:p-4">
      <button type="button" tabIndex={-1} aria-label={a.close} className="absolute inset-0 bg-ink-950/40" onClick={close} />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
        className="relative max-h-full w-full max-w-md overflow-y-auto rounded-t-[14px] border border-line bg-surface p-5 shadow-xl sm:rounded-[14px] sm:p-6"
      >
        <button
          type="button"
          onClick={close}
          aria-label={a.close}
          className="absolute right-3 top-3 rounded-md p-1.5 text-ink-500 hover:bg-ink-100 hover:text-ink-900"
        >
          <X className="h-4 w-4" aria-hidden />
        </button>
        <h2 id={titleId} className="pr-8 text-lg font-semibold text-ink-900">
          {a.dialogSignup}
        </h2>
        <p className="mb-4 mt-1 text-sm text-ink-500">{a.noPassword}</p>
        <EmailCodeForm locale={locale} onDone={close} autoFocus />
      </div>
    </div>
  );
}
