import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';

export const COOKIE_NOTICE_KEY = 'pycaret.cookieNotice.dismissed';

function wasDismissed(): boolean {
  try {
    return localStorage.getItem(COOKIE_NOTICE_KEY) === '1';
  } catch {
    return false;
  }
}

/**
 * Essential-storage notice. Hidden on the legal pages. It never covers
 * navigation: on desktop it is a compact card at the bottom right (the
 * sidebar is on the left); on phones it is a slim bar with an in-flow spacer
 * of the same height after the page, so the page scrolls clear of it. The
 * mobile drawer (z-50) stays above it.
 */
export function CookieNotice() {
  const { pathname } = useLocation();
  const { t } = useTranslation();
  const [dismissed, setDismissed] = useState(wasDismissed);
  const ref = useRef<HTMLDivElement>(null);
  const hidden = dismissed || pathname.startsWith('/legal/');

  const [height, setHeight] = useState(0);

  useEffect(() => {
    if (hidden) return;
    const measure = () => setHeight(ref.current?.offsetHeight ?? 0);
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, [hidden]);

  if (hidden) return null;

  return (
    <>
      <div
        ref={ref}
        role="region"
        aria-label={t('cookieNotice.regionLabel')}
        className="fixed inset-x-0 bottom-0 z-40 flex items-center gap-3 border-t border-[#ececef] bg-white px-4 py-2.5 shadow-lg dark:border-ink-800 dark:bg-ink-900 md:inset-x-auto md:bottom-4 md:right-4 md:max-w-xs md:flex-col md:items-stretch md:gap-2 md:rounded-xl md:border md:p-4"
      >
        <p className="min-w-0 flex-1 text-xs text-ink-700 dark:text-ink-300 md:text-sm">
          {t('cookieNotice.body')}{' '}
          <Link to="/legal/cookies" className="text-accent-600 hover:underline">
            {t('cookieNotice.policyLink')}
          </Link>
        </p>
        <button
          type="button"
          className="btn-accent shrink-0"
          onClick={() => {
            try {
              localStorage.setItem(COOKIE_NOTICE_KEY, '1');
            } catch {
              /* storage unavailable: dismiss for this session only */
            }
            setDismissed(true);
          }}
        >
          {t('cookieNotice.dismiss')}
        </button>
      </div>
      <div aria-hidden className="md:hidden" style={{ height }} data-testid="cookie-notice-spacer" />
    </>
  );
}
