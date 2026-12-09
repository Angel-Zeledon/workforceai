/** Shared labels and helpers of the feature store screens (no components: see FreshnessPill). */
import { useTranslation } from 'react-i18next';
import type { OnlineStatus } from './featstoreTypes';

export const ONLINE_STATUS_LABEL = {
  found: 'featureStore.detail.try.status.found',
  missing: 'featureStore.detail.try.status.missing',
  expired: 'featureStore.detail.try.status.expired',
  no_key: 'featureStore.detail.try.status.no_key',
} as const satisfies Record<OnlineStatus, string>;

/** Lookback choices (seconds); empty = no limit. */
export const LOOKBACK_OPTIONS = [
  { value: '', label: 'featureStore.lookback.none' },
  { value: '3600', label: 'featureStore.lookback.hour' },
  { value: '86400', label: 'featureStore.lookback.day' },
  { value: '604800', label: 'featureStore.lookback.week' },
  { value: '2592000', label: 'featureStore.lookback.month' },
  { value: '7776000', label: 'featureStore.lookback.quarter' },
  { value: '31536000', label: 'featureStore.lookback.year' },
] as const;

/** Automatic refresh choices (minutes); empty = off. */
export const SCHEDULE_OPTIONS = [
  { value: '', label: 'featureStore.schedule.off' },
  { value: '15', label: 'featureStore.schedule.m15' },
  { value: '60', label: 'featureStore.schedule.h1' },
  { value: '360', label: 'featureStore.schedule.h6' },
  { value: '1440', label: 'featureStore.schedule.d1' },
  { value: '10080', label: 'featureStore.schedule.w1' },
] as const;

/** Label of a lookback in seconds, falling back to hours for values set through the API. */
export function useLookbackLabel(): (seconds: number | null | undefined) => string {
  const { t } = useTranslation('data');
  return (seconds) => {
    if (!seconds) return t('featureStore.lookback.none');
    const known = LOOKBACK_OPTIONS.find((o) => o.value === String(seconds));
    if (known) return t(known.label);
    return t('featureStore.lookback.hours', { n: Math.round((seconds / 3600) * 10) / 10 });
  };
}

/** Label of a refresh schedule. */
export function useScheduleLabel(): (every: number | undefined, cron: string | undefined) => string {
  const { t } = useTranslation('data');
  return (every, cron) => {
    if (cron) return t('featureStore.schedule.cron', { cron });
    if (!every) return t('featureStore.schedule.off');
    const known = SCHEDULE_OPTIONS.find((o) => o.value === String(every));
    if (known) return t(known.label);
    return t('featureStore.schedule.minutes', { n: every });
  };
}

/** Comma-separated tags typed by a person, cleaned. */
export function parseTags(text: string): string[] {
  const seen = new Set<string>();
  for (const raw of text.split(',')) {
    const tag = raw.trim();
    if (tag) seen.add(tag.slice(0, 40));
  }
  return [...seen].slice(0, 20);
}
