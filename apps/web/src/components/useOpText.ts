/**
 * Plain-language names of operations. Known steps read from the `studio`
 * catalogue (`ops.*`); a step the UI does not know yet falls back to the
 * server's own name and description, so nothing ever shows a raw id alone.
 */

import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { StepCard } from '@/api/types';
import { useCatalogLocalizer } from '@/i18n/hyperparams';
import { opKey } from './columnBoard.helpers';

const KNOWN = [
  'imputation_mean',
  'imputation_median',
  'imputation_most_frequent',
  'imputation_constant',
  'standard_scaler',
  'minmax_scaler',
  'robust_scaler',
  'maxabs_scaler',
  'normalizer',
  'quantile_transformer',
  'power_transformer',
  'log_transform',
  'one_hot_encoding',
  'ordinal_encoding',
  'label_encoding',
  'frequency_encoding',
  'target_encoding',
  'binary_encoding',
  'date_extraction',
  'cyclical_encoding',
  'winsorization',
  'outlier_treatment',
  'drop_columns',
  'rename_columns',
  'change_dtype',
  'tfidf',
  'bag_of_words',
  'svd_text_features',
  'sentence_embeddings',
  'pca',
  'low_variance_removal',
  'correlation_removal',
  'feature_selection',
  'date_features',
  'numeric_combination',
  'group_statistics',
  'missing_indicator',
  'text_statistics',
] as const;
type KnownOp = (typeof KNOWN)[number];

interface OpLike {
  type: string;
  params: Record<string, unknown>;
}

export interface OpText {
  /** "Fill missing: median" */
  name: (op: OpLike) => string;
  /** One line of what it does. */
  what: (op: OpLike) => string;
  /** Name plus the setting that matters, for a chip. */
  chip: (op: OpLike, column?: string) => string;
}

export function useOpText(catalogById: Map<string, StepCard>): OpText {
  const { t } = useTranslation('studio');
  const { stepCard } = useCatalogLocalizer();
  return useMemo(() => {
    const known = (op: OpLike): KnownOp | null => {
      const key = opKey(op).replace(':', '_');
      return KNOWN.find((k) => k === key) ?? null;
    };
    const name = (op: OpLike): string => {
      const k = known(op);
      if (k) return t(`ops.${k}.name`);
      const card = catalogById.get(op.type);
      return card ? stepCard(card).name : t('stepList.unknown');
    };
    return {
      name,
      what: (op) => {
        const k = known(op);
        if (k) return t(`ops.${k}.what`);
        const card = catalogById.get(op.type);
        return card ? stepCard(card).description : '';
      },
      chip: (op, column) => {
        const base = name(op);
        if (op.type === 'change_dtype' && typeof op.params.dtype === 'string') {
          return `${base}: ${op.params.dtype}`;
        }
        if (op.type === 'rename_columns' && column) {
          const to = (op.params.mapping as Record<string, unknown> | undefined)?.[column];
          if (typeof to === 'string' && to && to !== column) return `${base}: ${to}`;
        }
        return base;
      },
    };
  }, [t, stepCard, catalogById]);
}
