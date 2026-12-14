import { SITE_URL } from '@/config';
import { currentLanguage } from '@/i18n';

/** The legal pages live once, on the public site, for both products (mymlflow.com/legal, /es/legal). */
export type LegalDoc = 'terms' | 'privacy' | 'cookies' | 'imprint' | 'dpa' | 'ai';

export function legalUrl(doc: LegalDoc, lang: string = currentLanguage()): string {
  return `${SITE_URL}${lang === 'es' ? '/es' : ''}/legal/${doc}/`;
}
