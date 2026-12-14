import type { TFunction } from 'i18next';

/** The sentence part for a sampling strategy; an unknown one is shown as the server sent it. */
export function strategyLabel(t: TFunction<'data'>, strategy: string): string {
  switch (strategy) {
    case 'all':
      return t('scale.strategy.all');
    case 'random':
      return t('scale.strategy.random');
    case 'stratified':
      return t('scale.strategy.stratified');
    case 'time_recent':
      return t('scale.strategy.time_recent');
    case 'time_ordered':
      return t('scale.strategy.time_ordered');
    default:
      return strategy;
  }
}
