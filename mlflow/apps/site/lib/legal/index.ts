import { ai } from './ai';
import { cookies } from './cookies';
import { dpa } from './dpa';
import { imprint } from './imprint';
import { privacy } from './privacy';
import { terms } from './terms';
import type { LegalDoc } from './types';

/** Order of the index and of the footer. */
export const LEGAL_DOCS: LegalDoc[] = [terms, privacy, cookies, imprint, dpa, ai];

export const LEGAL_SLUGS = LEGAL_DOCS.map((d) => d.slug as string);

export function getLegalDoc(slug: string): LegalDoc | undefined {
  return LEGAL_DOCS.find((d) => d.slug === slug);
}
