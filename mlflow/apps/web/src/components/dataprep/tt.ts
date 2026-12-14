import { useTranslation } from 'react-i18next';

export type Tt = (key: string, options?: Record<string, unknown>) => string;

/** Typed-key escape hatch: the keys of these files are checked by the catalogue tests. */
export function useTt(): Tt {
  const { t } = useTranslation('data');
  return t as unknown as Tt;
}
