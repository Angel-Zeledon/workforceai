'use client';

/**
 * Header account control: "Sign in" when signed out; the learner's first
 * name with a small menu (My certificates, Sign out) when signed in. Icon
 * only below 640px so the header fits at 375px.
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useId, useRef, useState } from 'react';
import { Award, ChevronDown, LogIn, LogOut, UserRound } from 'lucide-react';

import { firstName, openSignIn, signOut, useAcademySession } from '@/lib/academy';
import { ta } from '@/lib/academy-i18n';
import { certificatesHref } from '@/lib/course-links';
import { fmt, localeFromPath } from '@/lib/i18n';

export function AccountButton() {
  const pathname = usePathname();
  const locale = localeFromPath(pathname);
  const a = ta(locale);
  const { session } = useAcademySession();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const menuId = useId();

  useEffect(() => setOpen(false), [pathname]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  if (!session) {
    return (
      <button
        type="button"
        onClick={() => openSignIn('signin')}
        aria-label={a.signIn}
        className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-[9px] px-1.5 py-1.5 text-sm text-ink-700 transition-colors hover:bg-ink-100 hover:text-ink-900 sm:px-2"
      >
        <LogIn className="h-4 w-4 sm:hidden" aria-hidden />
        <span className="hidden sm:inline">{a.signIn}</span>
      </button>
    );
  }

  const name = firstName(session.learner.name) || session.learner.email;
  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        aria-controls={menuId}
        aria-label={fmt(a.signedInAs, { name })}
        className="inline-flex max-w-[9rem] items-center gap-1 rounded-[9px] px-1.5 py-1.5 text-sm font-medium text-ink-800 transition-colors hover:bg-ink-100 sm:px-2"
      >
        <UserRound className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
        <span className="hidden truncate sm:inline">{name}</span>
        <ChevronDown className="hidden h-3.5 w-3.5 shrink-0 text-ink-400 sm:block" aria-hidden />
      </button>
      {open && (
        <div
          id={menuId}
          role="menu"
          className="absolute right-0 top-full z-50 mt-1.5 w-56 rounded-[12px] border border-line bg-surface p-1 shadow-lg"
        >
          <p className="truncate px-3 py-2 text-xs text-ink-500">{session.learner.email}</p>
          <Link
            role="menuitem"
            href={certificatesHref(locale)}
            className="flex items-center gap-2 rounded-[8px] px-3 py-2 text-sm text-ink-800 hover:bg-ink-100"
          >
            <Award className="h-4 w-4 text-ink-400" aria-hidden />
            {a.myCertificates}
          </Link>
          <button
            role="menuitem"
            type="button"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              await signOut();
              setBusy(false);
              setOpen(false);
            }}
            className="flex w-full items-center gap-2 rounded-[8px] px-3 py-2 text-left text-sm text-ink-800 hover:bg-ink-100 disabled:opacity-60"
          >
            <LogOut className="h-4 w-4 text-ink-400" aria-hidden />
            {a.signOut}
          </button>
        </div>
      )}
    </div>
  );
}
