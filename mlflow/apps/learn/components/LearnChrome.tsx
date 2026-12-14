'use client';

/**
 * Header and footer for learning.mymlflow.com: brand, "Learn" label, the sections
 * (courses, certification exam, theory, verify a certificate), links back to
 * mymlflow.com (docs), the two products (Office / Labs tabs) and the EN / ES switch. Labels follow
 * the locale of the current path. Under 1024px the sections are a row below
 * the header that scrolls sideways (and away with the page).
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight, Languages } from 'lucide-react';

import { AccountButton } from '@/components/academy/AccountButton';
import { SignInDialog } from '@/components/academy/SignInDialog';
import { Wordmark } from '@/components/Wordmark';
import { ta } from '@/lib/academy-i18n';
import { catalogHref, certificationHref, productHref, verifyHref } from '@/lib/course-links';
import { LOCALES, localeFromPath, localePrefix, t, type Locale } from '@/lib/i18n';
import { LABS_URL, OFFICE_URL, PORTAL_URL, SITE_URL, type Product } from '@/lib/urls';

/** English path -> Spanish path of the pages that are not `/es` + the same path. */
const TRANSLATED: [string, string][] = [
  ['/training/certificate', '/capacitacion/certificado'],
  ['/training/exam', '/capacitacion/examen'],
  ['/training', '/capacitacion'],
];

function counterpart(pathname: string, target: Locale): string {
  for (const [en, es] of TRANSLATED) {
    for (const from of [en, es]) {
      if (pathname === from || pathname.startsWith(`${from}/`)) return (target === 'es' ? es : en) + pathname.slice(from.length);
    }
  }
  const current = localeFromPath(pathname);
  const bare = current === 'en' ? pathname : pathname.slice(localePrefix(current).length) || '/';
  return `${localePrefix(target)}${bare}`;
}

function LocaleSwitch() {
  const pathname = usePathname() ?? '/';
  const locale = localeFromPath(pathname);
  return (
    <div className="flex items-center gap-1 text-xs" aria-label={t(locale).language}>
      <Languages className="h-3.5 w-3.5 text-ink-400" aria-hidden />
      {LOCALES.map((l) => (
        <Link
          key={l}
          href={counterpart(pathname, l)}
          hrefLang={l}
          aria-current={l === locale ? 'true' : undefined}
          className={l === locale ? 'rounded px-1 font-semibold uppercase text-ink-900' : 'rounded px-1 uppercase text-ink-500 hover:text-ink-900'}
        >
          {l}
        </Link>
      ))}
    </div>
  );
}

interface NavItem {
  href: string;
  label: string;
  active: boolean;
  /** Only from 1280px. */
  wide?: boolean;
}

/**
 * Product the current page belongs to: /office and Office courses are Office;
 * everything else (Labs, theory, exam, certificates) is Labs. The home has none.
 */
function productOf(pathname: string, officeCourses: readonly string[]): Product | null {
  const parts = pathname.split('/').filter(Boolean);
  if (parts[0] === 'es') parts.shift();
  if (parts.length === 0) return null;
  if (parts[0] === 'office') return 'office';
  if (parts[0] === 'courses' && parts[1] && officeCourses.includes(parts[1])) return 'office';
  return 'labs';
}

function navItems(locale: Locale, pathname: string): NavItem[] {
  const d = t(locale);
  const exam = certificationHref(locale);
  const verify = verifyHref(locale);
  const inCourses = pathname.startsWith(catalogHref(locale)) && !/\/exam\/?$/.test(pathname);
  return [
    { href: catalogHref(locale), label: d.courses, active: inCourses },
    { href: exam, label: d.certification, active: pathname.startsWith(exam) || /\/courses\/[^/]+\/exam\/?$/.test(pathname) },
    { href: verify, label: d.verifyCertificate, active: pathname.startsWith(verify) },
    { href: `${SITE_URL}${localePrefix(locale)}/docs/`, label: d.docs, active: false, wide: true },
    { href: SITE_URL, label: 'mymlflow.com', active: false, wide: true },
  ];
}

function ProductTabs({ locale, product, className = '' }: { locale: Locale; product: Product | null; className?: string }) {
  const d = t(locale);
  const tabs: { id: Product; label: string }[] = [
    { id: 'office', label: d.productOffice },
    { id: 'labs', label: d.productLabs },
  ];
  return (
    <div role="group" aria-label={d.chooseArea} className={`inline-flex rounded-[9px] border border-line bg-canvas p-0.5 text-xs font-medium ${className}`}>
      {tabs.map((tab) => (
        <Link
          key={tab.id}
          href={productHref(locale, tab.id)}
          aria-current={product === tab.id ? 'true' : undefined}
          className={`whitespace-nowrap rounded-[7px] px-2.5 py-1 transition-colors ${
            product === tab.id ? 'bg-surface text-accent-700 shadow-sm' : 'text-ink-600 hover:text-ink-900'
          }`}
        >
          {tab.label}
        </Link>
      ))}
    </div>
  );
}

export function LearnHeader({ officeCourses = [] }: { officeCourses?: readonly string[] }) {
  const pathname = usePathname() ?? '/';
  const locale = localeFromPath(pathname);
  const d = t(locale);
  const product = productOf(pathname, officeCourses);
  const items = navItems(locale, pathname);
  const link = (it: NavItem) =>
    `whitespace-nowrap transition-colors ${it.active ? 'font-medium text-accent-700' : 'text-ink-600 hover:text-ink-900'} ${it.wide ? 'hidden xl:inline' : ''}`;
  return (
    <>
      <header className="sticky top-0 print:hidden z-40 border-b border-ink-100 bg-surface/80 backdrop-blur supports-[backdrop-filter]:bg-surface/60">
        <div className="mx-auto flex h-16 max-w-[90rem] items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3 sm:gap-6">
            <Link href={`${localePrefix(locale)}/`} aria-label="mymlflow learning home" className="flex shrink-0 items-center gap-2">
              <Wordmark size={32} />
              <span className="rounded-md bg-accent-50 px-1.5 py-0.5 text-xs font-semibold text-accent-700">{d.learn}</span>
            </Link>
            <ProductTabs locale={locale} product={product} className="hidden sm:inline-flex" />
            <nav aria-label="mymlflow learning" className="hidden items-center gap-6 text-sm lg:flex">
              {items.map((it) => (
                <Link key={it.href} href={it.href} aria-current={it.active ? 'page' : undefined} className={link(it)}>
                  {it.label}
                </Link>
              ))}
            </nav>
          </div>
          <div className="flex shrink-0 items-center gap-2 text-sm sm:gap-3">
            <LocaleSwitch />
            <AccountButton />
            <a
              href={product === 'office' ? OFFICE_URL : product === 'labs' ? LABS_URL : PORTAL_URL}
              className="hidden items-center gap-1.5 whitespace-nowrap sm:inline-flex rounded-[9px] bg-accent-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
            >
              {product === 'office' ? d.openOffice : product === 'labs' ? d.openLabs : d.openApp}
              <ArrowRight className="h-3.5 w-3.5" aria-hidden />
            </a>
          </div>
        </div>
      </header>
      <nav aria-label="mymlflow learning" className="overflow-x-auto border-b border-ink-100 px-4 sm:px-6 lg:hidden print:hidden">
        <ul className="flex items-center gap-5 text-sm">
          <li className="py-1.5 sm:hidden">
            <ProductTabs locale={locale} product={product} />
          </li>
          {items
            .filter((it) => !it.wide)
            .map((it) => (
              <li key={it.href}>
                <Link href={it.href} aria-current={it.active ? 'page' : undefined} className={`block py-2.5 ${link(it)}`}>
                  {it.label}
                </Link>
              </li>
            ))}
        </ul>
      </nav>
      {/* outside the header: its backdrop-filter would contain the fixed overlay */}
      <SignInDialog />
    </>
  );
}

export function LearnFooter() {
  const locale = localeFromPath(usePathname());
  const d = t(locale);
  const a = ta(locale);
  const links = [
    { href: catalogHref(locale), label: d.courses },
    { href: productHref(locale, 'office'), label: d.productOfficeFull },
    { href: productHref(locale, 'labs'), label: d.productLabsFull },
    { href: productHref(locale, 'labs'), label: d.curriculum },
    { href: certificationHref(locale), label: a.examTitle },
    { href: verifyHref(locale), label: a.verifyTitle },
    { href: `${SITE_URL}${localePrefix(locale)}/docs/`, label: d.docs },
    { href: SITE_URL, label: 'mymlflow.com' },
    { href: OFFICE_URL, label: 'office.mymlflow.com' },
    { href: LABS_URL, label: 'labs.mymlflow.com' },
    { href: PORTAL_URL, label: 'app.mymlflow.com' },
    { href: `${SITE_URL}${localePrefix(locale)}/legal/privacy/`, label: locale === 'es' ? 'Privacidad' : 'Privacy' },
    { href: `${SITE_URL}${localePrefix(locale)}/legal/terms/`, label: locale === 'es' ? 'Términos' : 'Terms' },
    { href: `${SITE_URL}${localePrefix(locale)}/legal/cookies/`, label: 'Cookies' },
    { href: `${SITE_URL}${localePrefix(locale)}/legal/`, label: locale === 'es' ? 'Legal' : 'Legal' },
  ];
  return (
    <footer className="border-t print:hidden border-ink-100 bg-ink-50/50">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-8 sm:px-6 md:flex-row md:items-center md:justify-between">
        <div>
          <Wordmark />
          <p className="mt-2 text-sm text-ink-500">{d.footerNote}</p>
        </div>
        <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
          {links.map((l) => (
            <li key={l.label}>
              <a href={l.href} className="text-ink-700 transition-colors hover:text-accent-600">
                {l.label}
              </a>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex items-center justify-center gap-4 border-t border-ink-100 py-4 text-xs text-ink-500">
        <span>&copy; {new Date().getFullYear()} mymlflow.</span>
        <LocaleSwitch />
      </div>
    </footer>
  );
}
