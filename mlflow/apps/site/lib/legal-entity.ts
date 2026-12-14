/**
 * Who is behind mymlflow, for every legal page (terms, privacy, cookies, imprint, DPA, AI).
 * One place: the pages read these values with {{key}} and never hard-code them.
 *
 * DEFAULTS decided by the owner on 2026-12-14 (holder based in Costa Rica). TO REPLACE when the company is
 * registered; nothing else needs to change:
 *   - legalName: «mymlflow» is the trade name. INTERNAL NOTE: replace with the registered company name.
 *   - taxId / registry: «en trámite» -> the real cédula jurídica and Registro Nacional data.
 *   - address: city only -> full street address (also required by the imprint, LSSI art. 10 style notices).
 *   - privacyEmail / legalEmail: confirm both mailboxes exist and are read.
 *   - dpo: «not appointed» -> a name or role if one is appointed (or when GDPR art. 37 requires it).
 *
 * `npm run check:legal` fails under NEXT_PUBLIC_LEGAL_STRICT=1 if any field is empty or still holds a
 * «[...]» marker, so a build never publishes a hole.
 */
import { SALES_EMAIL } from './app-url';

/** A value, or the same value per language. */
export type Bi = string | { en: string; es: string };

export const LEGAL_ENTITY = {
  legalName: 'mymlflow',
  tradeName: 'mymlflow',
  taxId: {
    en: 'Legal entity ID (cédula jurídica): in process',
    es: 'Cédula jurídica: en trámite',
  },
  address: 'San José, Costa Rica',
  country: { en: 'Costa Rica', es: 'Costa Rica' },
  registry: {
    en: 'Registro Nacional de Costa Rica: registration in process',
    es: 'Registro Nacional de Costa Rica: inscripción en trámite',
  },
  privacyEmail: 'privacy@mymlflow.com',
  legalEmail: 'legal@mymlflow.com',
  contactEmail: SALES_EMAIL,
  dpo: {
    en: 'Not appointed; privacy enquiries go to privacy@mymlflow.com',
    es: 'No designado; las consultas de privacidad van a privacy@mymlflow.com',
  },
  supervisoryAuthority: {
    en: 'PRODHAB, the Data Protection Agency of the Inhabitants of Costa Rica (Agencia de Protección de Datos de los Habitantes)',
    es: 'PRODHAB, la Agencia de Protección de Datos de los Habitantes de Costa Rica',
  },
  governingLaw: { en: 'the laws of Costa Rica', es: 'las leyes de Costa Rica' },
  courts: {
    en: 'the courts of San José, Costa Rica',
    es: 'los tribunales de San José, Costa Rica',
  },
} as const satisfies Record<string, Bi>;

export type EntityKey = keyof typeof LEGAL_ENTITY;

/** Date of the current version of every legal page (ISO). */
export const LEGAL_UPDATED = '2026-12-14';

export function entityValue(key: string, locale: 'en' | 'es'): string {
  const v = (LEGAL_ENTITY as Record<string, Bi>)[key];
  if (v === undefined) return `[UNKNOWN: ${key}]`;
  return typeof v === 'string' ? v : v[locale];
}

/** True for an empty value or a «[...]» marker (what `check:legal` rejects under NEXT_PUBLIC_LEGAL_STRICT=1). */
export function isPlaceholder(v: string): boolean {
  const s = v.trim();
  return s === '' || /\[[^\]]*\]/.test(s);
}

/** Keys whose value (in any language) is empty or a marker. */
export function pendingKeys(): string[] {
  return Object.entries(LEGAL_ENTITY as Record<string, Bi>)
    .filter(([, v]) => (typeof v === 'string' ? [v] : [v.en, v.es]).some(isPlaceholder))
    .map(([k]) => k);
}
