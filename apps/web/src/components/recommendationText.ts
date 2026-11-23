import type { TFunction } from 'i18next';
import type { StepRecommendation } from '@/api/types';

type Item = Record<string, unknown>;

function camel(code: string): string {
  return code.replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase());
}

/** Which `recommendations.item.<key>` template renders one entry of `items`. */
const ITEM_KEY: Record<string, string> = {
  imputeNumeric: 'missing',
  imputeCategorical: 'missing',
  oneHotLowCardinality: 'categories',
  frequencyHighCardinality: 'unique',
  robustScalerOutliers: 'outliers',
  standardScalerNormal: 'normal',
  dropHighlyCorrelatedColumns: 'pair',
};

/** Human label for the rule that produced a recommendation (never the raw id). */
export function recommendationRuleLabel(
  rec: Pick<StepRecommendation, 'rule'>,
  t: TFunction<'runs'>,
): string {
  return t(`recommendations.rule.${camel(rec.rule)}` as 'recommendations.title', {
    defaultValue: rec.rule.replace(/_/g, ' '),
  });
}

/**
 * The recommendation's reason in the reader's language
 * (`runs:recommendations.reason.<reason_code>`), falling back to the server's
 * English `reasoning` for an older server or an unknown code.
 */
export function recommendationReasonText(
  rec: Pick<StepRecommendation, 'reasoning' | 'reason_code' | 'reason_params'>,
  t: TFunction<'runs'>,
): string {
  if (!rec.reason_code || !rec.reason_params) return rec.reasoning;
  const key = camel(rec.reason_code);
  const params: Record<string, unknown> = { ...rec.reason_params };
  const items = params.items;
  if (Array.isArray(items)) {
    const itemKey = ITEM_KEY[key];
    params.details = items
      .map((it: Item) =>
        itemKey
          ? t(`recommendations.item.${itemKey}` as 'recommendations.title', it)
          : String(it.name ?? ''),
      )
      .join(', ');
  }
  return t(`recommendations.reason.${key}` as 'recommendations.title', {
    ...params,
    defaultValue: rec.reasoning,
  });
}
