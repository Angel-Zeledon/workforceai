'use client';

/** Compact footer; labels follow the locale of the current path. */
import Link from 'next/link';
import { usePathname } from 'next/navigation';

import { LocaleSwitcher } from '@/components/LocaleSwitcher';
import { Wordmark } from '@/components/Wordmark';
import { APP_URL, LEARN_URL, LOGIN_URL, SALES_EMAIL, SALES_URL } from '@/lib/app-url';
import { localeFromPath, localePrefix, t } from '@/lib/i18n';

export function SiteFooter() {
  const locale = localeFromPath(usePathname());
  const d = t(locale);
  const links = [
    { href: `${localePrefix(locale)}/docs/`, label: d.docs },
    { href: `${LEARN_URL}${localePrefix(locale)}/`, label: d.learn },
    { href: `${localePrefix(locale)}/#pricing`, label: d.pricing },
    { href: `${localePrefix(locale)}/#contact`, label: d.contact },
    { href: SALES_URL, label: SALES_EMAIL },
    { href: LOGIN_URL, label: d.signIn },
    { href: `${APP_URL}/legal/terms`, label: d.terms },
    { href: `${APP_URL}/legal/privacy`, label: d.privacy },
    { href: `${APP_URL}/legal/cookies`, label: d.cookies },
    { href: `${APP_URL}/status`, label: d.status },
  ];
  return (
    <footer className="border-t border-ink-100 bg-ink-50/50">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-8 sm:px-6 md:flex-row md:items-center md:justify-between">
        <div>
          <Wordmark />
          <p className="mt-2 text-sm text-ink-500">{d.tagline}</p>
        </div>
        <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {links.map((l) => (
            <li key={l.label}>
              <Link href={l.href} className="text-ink-700 transition-colors hover:text-accent-600">
                {l.label}
              </Link>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex items-center justify-center gap-4 border-t border-ink-100 py-4 text-xs text-ink-500">
        <span>
          &copy; {new Date().getFullYear()} mymlflow. {d.rights}
        </span>
        <LocaleSwitcher />
      </div>
    </footer>
  );
}
