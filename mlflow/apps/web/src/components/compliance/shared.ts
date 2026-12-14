import type { ComplianceState } from '@/api/types';

export const INPUT =
  'w-full rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';
export const LABEL =
  'mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-200';
export const MUTED_ERROR = 'text-[12.5px] text-danger-700 dark:text-danger-500';

export type Lang = 'en' | 'es';

export interface SectionProps {
  deploymentId: string;
  state: ComplianceState;
  lang: Lang;
}

/** The UI language as the two the API writes documents in. */
export function docLang(language: string | undefined): Lang {
  return language?.startsWith('es') ? 'es' : 'en';
}
