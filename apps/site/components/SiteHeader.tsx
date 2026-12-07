'use client';

/**
 * Sticky top header: wordmark, section links, Docs and Learn, sign-in for
 * existing customers and the primary "Contact sales" action. Labels follow
 * the locale of the current path (/es/... is Spanish).
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight } from 'lucide-react';

import { LocaleSwitcher } from '@/components/LocaleSwitcher';
import { Wordmark } from '@/components/Wordmark';
import { LEARN_URL, LOGIN_URL } from '@/lib/app-url';
import { localeFromPath, localePrefix, t } from '@/lib/i18n';

export function SiteHeader() {
  const pathname = usePathname() ?? '/';
  const locale = localeFromPath(pathname);
  const d = t(locale);
  const home = `${localePrefix(locale)}/`;
  const inDocs = pathname.includes('/docs');
  const nav = [
    { href: `${home}#product`, label: d.product },
    { href: `${home}#features`, label: d.features },
    { href: `${home}#pricing`, label: d.pricing },
    { href: `${home}#faq`, label: d.faq },
    { href: `${home}#contact`, label: d.contact },
  ];
  const linkCls = 'text-ink-600 transition-colors hover:text-ink-900';
  return (
    <header className="sticky top-0 z-40 border-b border-ink-100 bg-surface/80 backdrop-blur supports-[backdrop-filter]:bg-surface/60">
      <div className={`mx-auto flex h-16 items-center justify-between gap-3 px-4 sm:px-6 ${inDocs ? 'max-w-[90rem]' : 'max-w-6xl'}`}>
        <div className="flex min-w-0 items-center gap-8">
          <Link href={home} aria-label="mymlflow home" className="shrink-0">
            <Wordmark size={32} />
          </Link>
          <nav className="hidden items-center gap-6 text-sm md:flex">
            {nav.map((item) => (
              <Link key={item.href} href={item.href} className={linkCls}>
                {item.label}
              </Link>
            ))}
            <Link
              href={`${localePrefix(locale)}/docs/`}
              className={inDocs ? 'font-medium text-ink-900' : linkCls}
              aria-current={inDocs ? 'page' : undefined}
            >
              {d.docs}
            </Link>
            <a href={`${LEARN_URL}${localePrefix(locale)}/`} className={linkCls}>
              {d.learn}
            </a>
          </nav>
        </div>

        <div className="flex shrink-0 items-center gap-3 text-sm sm:gap-4">
          <div className="hidden sm:block">
            <LocaleSwitcher />
          </div>
          <Link href={`${localePrefix(locale)}/docs/`} className={`md:hidden ${inDocs ? 'font-medium text-ink-900' : linkCls}`}>
            {d.docs}
          </Link>
          <a href={LOGIN_URL} className={linkCls}>
            {d.signIn}
          </a>
          <a
            href={`${home}#contact`}
            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-[9px] bg-accent-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
          >
            {d.contactSales}
            <ArrowRight className="hidden h-3.5 w-3.5 sm:block" aria-hidden />
          </a>
        </div>
      </div>
    </header>
  );
}
