/** Links into the learning site's tracks (`apps/learn`). */
import { LEARN_URL } from '@/config';

export interface LearnLink {
  /** `data-engineer`, `data-scientist`, `data-analyst`, `dsmle` or `foundations`. */
  course: string;
  module?: string;
  step?: string;
}

/** Absolute URL of a track, one of its modules or one lesson, in the person's language. */
export function learnUrl(link: LearnLink, language: string): string {
  const prefix = language.startsWith('es') ? '/es' : '';
  const parts = [link.course, link.module, link.step].filter((p): p is string => !!p);
  return `${LEARN_URL}${prefix}/courses/${parts.join('/')}`;
}
