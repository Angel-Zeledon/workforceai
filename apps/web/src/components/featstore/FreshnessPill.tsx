/** Freshness of a feature view's online values as a pill. */
import { useTranslation } from 'react-i18next';
import type { FeatureFreshness, FreshnessState } from './featstoreTypes';

const FRESHNESS_LABEL = {
  off: 'featureStore.freshness.off',
  never: 'featureStore.freshness.never',
  fresh: 'featureStore.freshness.fresh',
  stale: 'featureStore.freshness.stale',
} as const satisfies Record<FreshnessState, string>;

const FRESHNESS_TONE: Record<FreshnessState, string> = {
  off: 'pill-neutral',
  never: 'pill-neutral',
  fresh: 'pill-success',
  stale: 'pill-warn',
};

export function FreshnessPill({ freshness }: { freshness: FeatureFreshness | null | undefined }) {
  const { t } = useTranslation('data');
  const state: FreshnessState = freshness?.state ?? 'never';
  return (
    <span className={FRESHNESS_TONE[state]} data-testid="freshness-pill">
      {t(FRESHNESS_LABEL[state])}
    </span>
  );
}
