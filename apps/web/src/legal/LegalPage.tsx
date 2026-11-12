import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { LegalFooter } from '@/legal/LegalFooter';

export const LEGAL_UPDATED = '2026-11-11';

export interface LegalSection {
  id: string;
  title: string;
  body: ReactNode;
}

/** Shared public layout for the Terms, Privacy and Cookie pages. */
export function LegalPage({
  title,
  sections,
}: {
  title: string;
  sections: LegalSection[];
}) {
  return (
    <div className="min-h-screen bg-[#f7f7f8] dark:bg-ink-950">
      <header className="border-b border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
        <div className="mx-auto flex max-w-[720px] items-center justify-between px-4 py-3">
          <Link
            to="/"
            className="text-sm font-semibold text-ink-900 dark:text-ink-50"
          >
            PyCaret
          </Link>
          <Link to="/login" className="text-sm text-accent-600 hover:underline">
            Sign in
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-[720px] px-4 py-10">
        <h1 className="text-2xl font-semibold tracking-tight text-ink-900 dark:text-ink-50">
          {title}
        </h1>
        <p className="mt-1 text-sm text-ink-500">
          Last updated {LEGAL_UPDATED}
        </p>
        <div
          role="note"
          className="mt-5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200"
        >
          Template — have this reviewed by legal counsel before publishing.
        </div>
        <nav
          aria-label="Table of contents"
          className="mt-6 rounded-xl border border-[#ececef] bg-white p-4 dark:border-ink-800 dark:bg-ink-900"
        >
          <p className="text-xs font-medium uppercase tracking-wide text-ink-500">
            Contents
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
