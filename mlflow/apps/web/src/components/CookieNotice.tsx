import { useEffect, useRef, useState } from 'react';
import { legalUrl } from '@/legal/legalUrl';
import { useLocation } from 'react-router-dom';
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
 * Essential-storage notice, shown once per browser (dismissal is kept in
 * localStorage). Hidden on the legal pages. It is a slim bar along the bottom
 * with an in-flow spacer of the same height after the page, so the page
 * scrolls clear of it and it never covers an action button. On desktop the bar
 * starts to the right of the sidebar, so the sidebar's own buttons stay free.
 * The mobile drawer (z-50) stays above it.
 */
export function CookieNotice() {
  const { pathname } = useLocation();
  const { t } = useTranslation();
  const [dismissed, setDismissed] = useState(wasDismissed);
  const ref = useRef<HTMLDivElement>(null);
  const hidden = dismissed || pathname.startsWith('/legal/');

  const [height, setHeight] = useState(0);
  const [left, setLeft] = useState(0);

  useEffect(() => {
    if (hidden) return;
    const aside = () => document.querySelector('aside[data-collapsed]');
    const measure = () => {
      setHeight(ref.current?.offsetHeight ?? 0);
      setLeft(Math.round(aside()?.getBoundingClientRect().width ?? 0));
    };
    measure();
    window.addEventListener('resize', measure);
    // The sidebar can collapse or expand while the notice is up.
    const side = aside();
    const ro = side && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null;
    if (side && ro) ro.observe(side);
    return () => {
      window.removeEventListener('resize', measure);
      ro?.disconnect();
    };
  }, [hidden, pathname]);

  if (hidden) return null;

  return (
    <>
      <div
        ref={ref}
        role="region"
        aria-label={t('cookieNotice.regionLabel')}
        style={{ '--cookie-left': `${left}px` } as React.CSSProperties}
        className="fixed inset-x-0 bottom-0 z-40 flex items-center gap-3 border-t border-[#ececef] bg-white px-4 py-2.5 shadow-lg dark:border-ink-800 dark:bg-ink-900 md:left-[var(--cookie-left)]"
      >
        <p className="min-w-0 flex-1 text-xs text-ink-700 dark:text-ink-300 md:text-sm">
          {t('cookieNotice.body')}{' '}
          <a href={legalUrl('cookies')} target="_blank" rel="noopener noreferrer" className="text-accent-600 hover:underline">
            {t('cookieNotice.policyLink')}
          </a>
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
      <div aria-hidden style={{ height }} data-testid="cookie-notice-spacer" />
    </>
  );
}
