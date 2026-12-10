import { useTranslation } from 'react-i18next';

export type LooseT = (key: string, options?: Record<string, unknown>) => string;

/** `automation` translator with free-form keys (`pipelines.*`; en/es parity is a test). */
export function usePt(): { t: LooseT; lang: string } {
  const { t, i18n } = useTranslation('automation');
  return { t: t as unknown as LooseT, lang: i18n.language };
}
