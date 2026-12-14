import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { legalUrl } from '@/legal/legalUrl';
import { redirectTo } from '@/legal/redirect';

/**
 * The old in-app /legal/<doc> routes (bookmarks, old e-mails) now send the reader to the single
 * set of legal pages on the public site, in the interface language.
 */
export function LegalRedirect({ doc }: { doc: 'terms' | 'privacy' | 'cookies' }) {
  const { t } = useTranslation();
  const href = legalUrl(doc);
  useEffect(() => {
    redirectTo(href);
  }, [href]);
  return (
    <main className="mx-auto max-w-[720px] px-4 py-10">
      <a href={href} className="text-sm text-accent-600 hover:underline">
        {t(`legal.titles.${doc}`)}
      </a>
    </main>
  );
}
