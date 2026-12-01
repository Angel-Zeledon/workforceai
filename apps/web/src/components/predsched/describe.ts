import type { TFunction } from 'i18next';
import type { PredTimetable } from '@/api/types';
import { timetableParts, weekdayLabel } from './predSchedule.helpers';

/** "Every Monday at 08:00 (Europe/Madrid)" in the user's language. */
export function describeTimetable(
  t: TFunction<'deploy'>,
  locale: string,
  tt: PredTimetable,
  zone: string,
): string {
  const { key, params } = timetableParts(tt, (d) => weekdayLabel(d, locale));
  const text = t(`predSchedule.timetable.${key}`, params);
  return t('predSchedule.timetable.zone', { text, zone });
}
