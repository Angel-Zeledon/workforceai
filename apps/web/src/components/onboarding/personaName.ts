import { useTranslation } from 'react-i18next';
import type { Persona } from '@/nav/personas';

/** The persona's name in the person's language ("Data engineer"). */
export function useUiPersonaName(persona: Persona): string {
  const { t } = useTranslation('nav');
  return t(`personas.names.${persona}`);
}
