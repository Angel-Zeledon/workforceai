/**
 * i18n bootstrap (ADR in docs/revamp/DECISIONS.md, "Interface languages").
 *
 * Importing this module initialises the shared i18next instance
 * synchronously: catalogues are bundled (no HTTP backend), so the first
 * render already has the right language and tests need no `await`.
 *
 * Language resolution: an explicit choice saved in localStorage wins,
 * otherwise the browser language (`es-MX` -> `es`), otherwise English.
 * The server has no per-user preference field, so the choice is per browser.
 */
import i18n from 'i18next';
import LanguageDetector from 'i18next-browser-languagedetector';
import { initReactI18next } from 'react-i18next';
import { NAMESPACES, resources } from '@/i18n/resources';

export const SUPPORTED_LANGUAGES = ['en', 'es'] as const;
export type Language = (typeof SUPPORTED_LANGUAGES)[number];

/** localStorage key holding the user's explicit language choice. */
export const LANGUAGE_STORAGE_KEY = 'pycaret-lang';

export function isLanguage(v: unknown): v is Language {
  return typeof v === 'string' && (SUPPORTED_LANGUAGES as readonly string[]).includes(v);
}

void i18n
  .use(LanguageDetector)
  .use(initReactI18next)
  .init({
    resources,
    ns: NAMESPACES,
    defaultNS: 'common',
    fallbackLng: 'en',
    supportedLngs: SUPPORTED_LANGUAGES,
    nonExplicitSupportedLngs: true,
    load: 'languageOnly',
    initAsync: false,
    interpolation: { escapeValue: false }, // React already escapes.
    returnNull: false,
    detection: {
      order: ['localStorage', 'navigator'],
      lookupLocalStorage: LANGUAGE_STORAGE_KEY,
      caches: [], // Only an explicit pick is persisted (see setLanguage).
    },
    react: { useSuspense: false },
  });

function syncDocumentLang(): void {
  if (typeof document !== 'undefined') document.documentElement.lang = currentLanguage();
}
syncDocumentLang();
i18n.on('languageChanged', syncDocumentLang);

/** The active supported language (`en` when detection found something else). */
export function currentLanguage(): Language {
  const lng = i18n.resolvedLanguage ?? i18n.language;
  return isLanguage(lng) ? lng : 'en';
}

/** Switch language and remember the choice in this browser. */
export async function setLanguage(lng: Language): Promise<void> {
  try {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, lng);
  } catch {
    /* storage unavailable: the switch still applies to this session */
  }
  await i18n.changeLanguage(lng);
}

export { i18n };
