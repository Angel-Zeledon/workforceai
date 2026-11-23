'use client';

/**
 * Header and footer for learning.mlflow.es: brand, "Learn" label, links back
 * to mlflow.es (docs) and app.mlflow.es, and the EN / ES switch. Labels follow
 * the locale of the current path.
 */
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight, Languages } from 'lucide-react';

import { AccountButton } from '@/components/academy/AccountButton';
import { SignInDialog } from '@/components/academy/SignInDialog';
import { Wordmark } from '@/components/Wordmark';
import { ta } from '@/lib/academy-i18n';
import { catalogHref, verifyHref } from '@/lib/course-links';
import { LOCALES, localeFromPath, localePrefix, t, type Locale } from '@/lib/i18n';
import { APP_URL, SITE_URL } from '@/lib/urls';

function counterpart(pathname: string, target: Locale): string {
  const cert = /^\/(?:training\/certificate|capacitacion\/certificado)\/(.*)$/.exec(pathname);
  if (cert) return `${target === 'es' ? '/capacitacion/certificado' : '/training/certificate'}/${cert[1]}`;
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

export function LearnHeader() {
  const locale = localeFromPath(usePathname());
  const d = t(locale);
  const link = 'text-ink-600 transition-colors hover:text-ink-900';
  return (
    <>
      <header className="sticky top-0 print:hidden z-40 border-b border-ink-100 bg-surface/80 backdrop-blur supports-[backdrop-filter]:bg-surface/60">
        <div className="mx-auto flex h-16 max-w-[90rem] items-center justify-between gap-3 px-4 sm:px-6">
          <div className="flex min-w-0 items-center gap-3 sm:gap-6">
            <Link href={`${localePrefix(locale)}/`} aria-label="mlflow learning home" className="flex shrink-0 items-center gap-2">
              <Wordmark size={32} />
              <span className="rounded-md bg-accent-50 px-1.5 py-0.5 text-xs font-semibold text-accent-700">{d.learn}</span>
            </Link>
            <Link href={catalogHref(locale)} className={`text-sm md:hidden ${link}`}>
              {d.courses}
            </Link>
            <nav className="hidden items-center gap-6 text-sm md:flex">
              <Link href={catalogHref(locale)} className={link}>
                {d.courses}
              </Link>
              <Link href={`${localePrefix(locale)}/`} className={link}>
                {d.curriculum}
              </Link>
              <a href={`${SITE_URL}${localePrefix(locale)}/docs/`} className={link}>
                {d.docs}
              </a>
              <a href={SITE_URL} className={link}>
                mlflow.es
              </a>
            </nav>
          </div>
          <div className="flex shrink-0 items-center gap-2 text-sm sm:gap-3">
            <LocaleSwitch />
            <AccountButton />
            <a
              href={APP_URL}
              className="hidden items-center gap-1.5 whitespace-nowrap sm:inline-flex rounded-[9px] bg-accent-600 px-3 py-1.5 text-xs font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
            >
              {d.openApp}
              <ArrowRight className="h-3.5 w-3.5" aria-hidden />
            </a>
          </div>
        </div>
      </header>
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
    { href: `${localePrefix(locale)}/`, label: d.curriculum },
    { href: verifyHref(locale), label: a.verifyTitle },
    { href: `${SITE_URL}${localePrefix(locale)}/docs/`, label: d.docs },
    { href: SITE_URL, label: 'mlflow.es' },
    { href: APP_URL, label: 'app.mlflow.es' },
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
        <span>&copy; {new Date().getFullYear()} mlflow.</span>
        <LocaleSwitch />
      </div>
    </footer>
  );
}
