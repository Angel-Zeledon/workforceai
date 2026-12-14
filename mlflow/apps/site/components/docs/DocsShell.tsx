/** Docs layout: sidebar (drawer on mobile) + page. */
import type { ReactNode } from 'react';

import { DocsSidebar } from '@/components/docs/DocsSidebar';
import { getNav } from '@/lib/docs/content';
import type { Locale } from '@/lib/i18n';

export function DocsShell({ locale, children }: { locale: Locale; children: ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-[90rem] px-4 sm:px-6 lg:flex lg:gap-10">
      <DocsSidebar sections={getNav(locale)} locale={locale} />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}
