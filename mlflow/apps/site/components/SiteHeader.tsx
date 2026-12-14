'use client';

/**
 * Sticky top header of the mymlflow brand site: wordmark, the two products
 * (Office, Labs), Learning, Docs, "Enter" (the app portal) and the primary
 * "Contact sales" action. Labels follow the locale of the current path
 * (/es/... is Spanish). Under 768px the links move into a menu.
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { ArrowRight, Menu, X } from 'lucide-react';

import { LocaleSwitcher } from '@/components/LocaleSwitcher';
import { Wordmark } from '@/components/Wordmark';
import { LEARN_URL, PORTAL_URL, learnHref, type Product } from '@/lib/app-url';
import { localeFromPath, localePrefix, t } from '@/lib/i18n';

/** Product a path belongs to, if any (`bare` has no locale prefix). */
export function productOfPath(bare: string): Product | null {
  if (/^\/(office|docs\/office)(\/|$)/.test(bare)) return 'office';
  if (/^\/(labs|docs|features)(\/|$)/.test(bare)) return 'labs';
  return null;
}

export function SiteHeader() {
  const pathname = usePathname() ?? '/';
  const locale = localeFromPath(pathname);
  const d = t(locale);
  const prefix = localePrefix(locale);
  const [menu, setMenu] = useState(false);
  useEffect(() => setMenu(false), [pathname]);

  const bare = locale === 'en' ? pathname : pathname.slice(prefix.length) || '/';
  const product = productOfPath(bare);
  const inDocs = bare.startsWith('/docs');
  const home = `${prefix}/`;
  // Pages that carry the contact form: the home page and each product page.
  const hasContact = bare === '/' || /^\/(office|labs)\/?$/.test(bare);
  const contactHref = hasContact ? '#contact' : `${home}#contact`;

  const items = [
    { href: `${prefix}/office/`, label: d.office, active: product === 'office' && !inDocs },
    { href: `${prefix}/labs/`, label: d.labs, active: product === 'labs' && !inDocs },
    {
      href: product ? learnHref(product, prefix) : `${LEARN_URL}${prefix}/`,
      label: d.learn,
      active: false,
      external: true,
    },
    { href: `${prefix}/docs/${product === 'labs' ? '' : 'office/'}`, label: d.docs, active: inDocs },
  ];
  const linkCls = 'text-ink-600 transition-colors hover:text-ink-900';
  const activeCls = 'font-medium text-ink-900';

  return (
    <header className="sticky top-0 z-40 border-b border-ink-100 bg-surface/80 backdrop-blur supports-[backdrop-filter]:bg-surface/60">
      <div className={`mx-auto flex h-16 items-center justify-between gap-3 px-4 sm:px-6 ${inDocs ? 'max-w-[90rem]' : 'max-w-6xl'}`}>
        <div className="flex min-w-0 items-center gap-8">
          <Link href={home} aria-label="mymlflow home" className="shrink-0">
            <Wordmark size={32} />
          </Link>
          <nav className="hidden items-center gap-6 text-sm md:flex" aria-label="Main">
            {items.map((item) =>
              item.external ? (
                <a key={item.label} href={item.href} className={linkCls}>
                  {item.label}
                </a>
              ) : (
                <Link key={item.label} href={item.href} className={item.active ? activeCls : linkCls} aria-current={item.active ? 'page' : undefined}>
                  {item.label}
                </Link>
              ),
            )}
          </nav>
        </div>

        <div className="flex shrink-0 items-center gap-3 text-sm sm:gap-4">
          <div className="hidden sm:block">
            <LocaleSwitcher />
          </div>
          <a href={PORTAL_URL} className={`hidden md:inline ${linkCls}`}>
            {d.enter}
          </a>
          <a
            href={contactHref}
            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-[9px] bg-accent-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
          >
            {d.contactSales}
            <ArrowRight className="hidden h-3.5 w-3.5 sm:block" aria-hidden />
          </a>
          <button
            type="button"
            onClick={() => setMenu((v) => !v)}
            className="rounded-md p-1.5 text-ink-700 hover:bg-ink-100 md:hidden"
            aria-expanded={menu}
            aria-label={d.menu}
          >
            {menu ? <X className="h-5 w-5" aria-hidden /> : <Menu className="h-5 w-5" aria-hidden />}
          </button>
        </div>
      </div>

      {menu && (
        <nav className="border-t border-ink-100 bg-surface px-4 py-3 md:hidden" aria-label="Main">
          <ul className="space-y-1 text-sm">
            {items.map((item) => (
              <li key={item.label}>
                {item.external ? (
                  <a href={item.href} className="block rounded-lg px-2 py-2 text-ink-700 hover:bg-ink-100">
                    {item.label}
                  </a>
                ) : (
                  <Link href={item.href} className={`block rounded-lg px-2 py-2 hover:bg-ink-100 ${item.active ? activeCls : 'text-ink-700'}`}>
                    {item.label}
                  </Link>
                )}
              </li>
            ))}
            <li>
              <a href={PORTAL_URL} className="block rounded-lg px-2 py-2 text-ink-700 hover:bg-ink-100">
                {d.enter}
              </a>
            </li>
          </ul>
          <div className="mt-2 border-t border-ink-100 pt-3 sm:hidden">
            <LocaleSwitcher />
          </div>
        </nav>
      )}
    </header>
  );
}
