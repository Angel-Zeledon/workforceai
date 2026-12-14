'use client';

/**
 * EN / ES switch for translated pages (home, /office, /labs, /features, docs).
 * Maps the current page to its counterpart: /docs/x/ <-> /es/docs/x/,
 * /office/ <-> /es/office/. Hidden elsewhere.
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Languages } from 'lucide-react';

import { LOCALES, localeFromPath, localePrefix, t, type Locale } from '@/lib/i18n';

export function counterpart(pathname: string, target: Locale): string {
  const current = localeFromPath(pathname);
  const bare = current === 'en' ? pathname : pathname.slice(localePrefix(current).length) || '/';
  return `${localePrefix(target)}${bare}`;
}

export function LocaleSwitcher() {
  const pathname = usePathname() ?? '/';
  const locale = localeFromPath(pathname);
  const bare = locale === 'en' ? pathname : pathname.slice(localePrefix(locale).length);
  if (!(bare === '' || bare === '/' || bare.startsWith('/docs') || /^\/(office|labs|features)\/?$/.test(bare))) return null;
  return (
    <div className="flex items-center gap-1 text-xs" aria-label={t(locale).language}>
      <Languages className="h-3.5 w-3.5 text-ink-400" aria-hidden />
      {LOCALES.map((l) => (
        <Link
          key={l}
          href={counterpart(pathname, l)}
          hrefLang={l}
          aria-current={l === locale ? 'true' : undefined}
          className={
            l === locale
              ? 'rounded px-1 font-semibold uppercase text-ink-900'
              : 'rounded px-1 uppercase text-ink-500 hover:text-ink-900'
          }
        >
          {l}
        </Link>
      ))}
    </div>
  );
}
