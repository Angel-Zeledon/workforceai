import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { currentLanguage } from '@/i18n';
import { formatDate } from '@/i18n/format';
import { LegalFooter } from '@/legal/LegalFooter';
import { APP_NAME } from '@/config';

export const LEGAL_UPDATED = '2026-11-11';

export interface LegalSection {
  id: string;
  title: string;
  body: ReactNode;
}

/**
 * Shared public layout for the Terms, Privacy and Cookie pages.
 *
 * The document bodies stay English-only: translations need legal review
 * before they can be published. The chrome around them follows the
 * interface language, and non-English readers get a note saying so.
 */
export function LegalPage({
  doc,
  sections,
}: {
  doc: 'terms' | 'privacy' | 'cookies';
  sections: LegalSection[];
}) {
  const { t } = useTranslation();
  const title = t(`legal.titles.${doc}`);
  return (
    // lang="en": screen readers must read the English body as English.

    <div lang="en" className="min-h-screen bg-[#f7f7f8] dark:bg-ink-950">
      <header className="border-b border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
        <div className="mx-auto flex max-w-[720px] items-center justify-between px-4 py-3">
          <Link
            to="/"
            className="text-sm font-semibold text-ink-900 dark:text-ink-50"
          >
            {APP_NAME}
          </Link>
          <Link lang={currentLanguage()} to="/login" className="text-sm text-accent-600 hover:underline">
            {t('login.title', { ns: 'auth' })}
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-[720px] px-4 py-10">
        <h1 lang={currentLanguage()} className="text-2xl font-semibold tracking-tight text-ink-900 dark:text-ink-50">
          {title}
        </h1>
        <p lang={currentLanguage()} className="mt-1 text-sm text-ink-500">
          {t('legal.lastUpdated', { date: formatDate(LEGAL_UPDATED, { dateStyle: 'long', timeZone: 'UTC' }) })}
        </p>
        {currentLanguage() !== 'en' && (
          <div
            role="note"
            lang={currentLanguage()}
            className="mt-5 rounded-lg border border-accent-200 bg-accent-50 px-4 py-3 text-sm text-accent-900 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-100"
          >
            {t('legal.englishOnly')}
          </div>
        )}
        <div
          role="note"
          lang={currentLanguage()}
          className="mt-5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200"
        >
          {t('legal.templateNote')}
        </div>
        <nav
          aria-labelledby="legal-toc-heading"
          className="mt-6 rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900"
        >
          <p
            id="legal-toc-heading"
            lang={currentLanguage()}
            className="text-xs font-medium uppercase tracking-wide text-ink-500"
          >
            {t('legal.contents')}
          </p>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm">
            {sections.map((s) => (
              <li key={s.id}>
                <a
                  href={`#${s.id}`}
                  className="text-accent-600 hover:underline"
                >
                  {s.title}
                </a>
              </li>
            ))}
          </ol>
        </nav>
        <div className="mt-8 space-y-8">
          {sections.map((s) => (
            <section key={s.id} id={s.id} className="scroll-mt-6">
              <h2 className="text-lg font-semibold text-ink-900 dark:text-ink-50">
                {s.title}
              </h2>
              <div className="mt-2 space-y-3 text-sm leading-relaxed text-ink-700 dark:text-ink-300">
                {s.body}
              </div>
            </section>
          ))}
        </div>
        <LegalFooter className="mt-12 border-t border-[#ececef] pt-6 dark:border-ink-800" />
      </main>
    </div>
  );
}
