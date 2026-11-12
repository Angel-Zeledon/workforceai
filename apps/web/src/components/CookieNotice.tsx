import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';

export const COOKIE_NOTICE_KEY = 'pycaret.cookieNotice.dismissed';

function wasDismissed(): boolean {
  try {
    return localStorage.getItem(COOKIE_NOTICE_KEY) === '1';
  } catch {
    return false;
  }
}

/** Bottom-left essential-storage notice. Hidden on the legal pages. */
export function CookieNotice() {
  const { pathname } = useLocation();
  const [dismissed, setDismissed] = useState(wasDismissed);

  if (dismissed || pathname.startsWith('/legal/')) return null;

  return (
    <div
      role="region"
      aria-label="Storage notice"
      className="fixed bottom-4 left-4 right-4 z-50 max-w-sm rounded-xl border border-[#ececef] bg-white p-4 shadow-lg dark:border-ink-800 dark:bg-ink-900"
    >
      <p className="text-sm text-ink-700 dark:text-ink-300">
        We only use essential storage to keep you signed in and remember your
        preferences.{' '}
        <Link to="/legal/cookies" className="text-accent-600 hover:underline">
          Cookie policy
        </Link>
      </p>
      <button
        type="button"
        className="btn-accent mt-3"
        onClick={() => {
          try {
            localStorage.setItem(COOKIE_NOTICE_KEY, '1');
          } catch {
            /* storage unavailable: dismiss for this session only */
          }
          setDismissed(true);
        }}
      >
        Got it
      </button>
    </div>
  );
}
