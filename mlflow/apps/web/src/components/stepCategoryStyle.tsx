/**
 * Shared category → icon/color mapping for Pipeline Studio's step
 * catalog + canvas blocks. Visually extends `PipelineDiagram.tsx`'s
 * category-color vocabulary (same "one accent color family per kind of
 * transform" idea) without importing its internals — that component
 * renders a *fitted* pipeline read-only; this one renders the *editable*
 * recipe, so they're intentionally decoupled.
 *
 * Known categories today (engine `StepCard.category`): structural,
 * imputation, scaling, encoding, dimensionality, feature_selection,
 * outliers, datetime, text. Anything else (future engine additions)
 * falls back to `DEFAULT_CATEGORY_META` — this map must never be the
 * reason a new step type fails to render.
 */

import type { ReactNode } from 'react';
import type { TFunction } from 'i18next';

type CategoryLabelKey =
  | 'categories.structural'
  | 'categories.imputation'
  | 'categories.scaling'
  | 'categories.encoding'
  | 'categories.dimensionality'
  | 'categories.featureSelection'
  | 'categories.outliers'
  | 'categories.datetime'
  | 'categories.text'
  | 'categories.other';

export interface CategoryMeta {
  /** `studio` catalogue key for a known category; null for a category the
   *  UI does not know yet (then `rawLabel`, derived from the engine id, is shown). */
  labelKey: CategoryLabelKey | null;
  rawLabel: string;
  chip: string;
  iconBg: string;
  iconFg: string;
  icon: ReactNode;
}

const iconProps = {
  width: 14,
  height: 14,
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 2,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true,
};

const CATEGORY_META: Record<string, CategoryMeta> = {
  structural: {
    labelKey: 'categories.structural',
    rawLabel: '',
    chip: 'bg-ink-100 text-ink-700 dark:bg-ink-800 dark:text-ink-300',
    iconBg: 'bg-ink-100 dark:bg-ink-800',
    iconFg: 'text-ink-700 dark:text-ink-300',
    icon: (
      <svg {...iconProps}>
        <rect x="3" y="3" width="7" height="7" rx="1" />
        <rect x="14" y="3" width="7" height="7" rx="1" />
        <rect x="3" y="14" width="7" height="7" rx="1" />
      </svg>
    ),
  },
  imputation: {
    labelKey: 'categories.imputation',
    rawLabel: '',
    chip: 'bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300',
    iconBg: 'bg-amber-100 dark:bg-amber-500/15',
    iconFg: 'text-amber-700 dark:text-amber-300',
    icon: (
      <svg {...iconProps}>
        <path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1" />
      </svg>
    ),
  },
  scaling: {
    labelKey: 'categories.scaling',
    rawLabel: '',
    chip: 'bg-sky-50 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300',
    iconBg: 'bg-sky-100 dark:bg-sky-500/15',
    iconFg: 'text-sky-700 dark:text-sky-300',
    icon: (
      <svg {...iconProps}>
        <path d="M7 3v18M4 6l3-3 3 3M4 18l3 3 3-3M14 8h6M14 12h6M14 16h6" />
      </svg>
    ),
  },
  encoding: {
    labelKey: 'categories.encoding',
    rawLabel: '',
    chip: 'bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300',
    iconBg: 'bg-violet-100 dark:bg-violet-500/15',
    iconFg: 'text-violet-700 dark:text-violet-300',
    icon: (
      <svg {...iconProps}>
        <path d="M4 9h16M4 15h16M10 3L8 21M16 3l-2 18" />
      </svg>
    ),
  },
  dimensionality: {
    labelKey: 'categories.dimensionality',
    rawLabel: '',
    chip: 'bg-cyan-50 text-cyan-700 dark:bg-cyan-500/15 dark:text-cyan-300',
    iconBg: 'bg-cyan-100 dark:bg-cyan-500/15',
    iconFg: 'text-cyan-700 dark:text-cyan-300',
    icon: (
      <svg {...iconProps}>
        <circle cx="12" cy="12" r="8" />
        <circle cx="12" cy="12" r="3" />
      </svg>
    ),
  },
  feature_selection: {
    labelKey: 'categories.featureSelection',
    rawLabel: '',
    chip: 'bg-fuchsia-50 text-fuchsia-700 dark:bg-fuchsia-500/15 dark:text-fuchsia-300',
    iconBg: 'bg-fuchsia-100 dark:bg-fuchsia-500/15',
    iconFg: 'text-fuchsia-700 dark:text-fuchsia-300',
    icon: (
      <svg {...iconProps}>
        <polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3" />
      </svg>
    ),
  },
  outliers: {
    labelKey: 'categories.outliers',
    rawLabel: '',
    chip: 'bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300',
    iconBg: 'bg-rose-100 dark:bg-rose-500/15',
    iconFg: 'text-rose-700 dark:text-rose-300',
    icon: (
      <svg {...iconProps}>
        <path d="M12 9v4M12 17h.01" />
        <circle cx="12" cy="12" r="9" />
      </svg>
    ),
  },
  datetime: {
    labelKey: 'categories.datetime',
    rawLabel: '',
    chip: 'bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300',
    iconBg: 'bg-teal-100 dark:bg-teal-500/15',
    iconFg: 'text-teal-700 dark:text-teal-300',
    icon: (
      <svg {...iconProps}>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v5l3 3" />
      </svg>
    ),
  },
  text: {
    labelKey: 'categories.text',
    rawLabel: '',
    chip: 'bg-lime-50 text-lime-700 dark:bg-lime-500/15 dark:text-lime-300',
    iconBg: 'bg-lime-100 dark:bg-lime-500/15',
    iconFg: 'text-lime-700 dark:text-lime-300',
    icon: (
      <svg {...iconProps}>
        <path d="M4 6h16M4 12h10M4 18h7" />
      </svg>
    ),
  },
};

export const DEFAULT_CATEGORY_META: CategoryMeta = {
  labelKey: 'categories.other',
  rawLabel: '',
  chip: 'bg-ink-100 text-ink-600 dark:bg-ink-800 dark:text-ink-300',
  iconBg: 'bg-ink-100 dark:bg-ink-800',
  iconFg: 'text-ink-700 dark:text-ink-300',
  icon: (
    <svg {...iconProps}>
      <rect x="4" y="4" width="16" height="16" rx="3" />
    </svg>
  ),
};

/** Never throws / returns undefined — future engine categories still
 *  render with a sensible neutral style instead of breaking the UI. */
export function getCategoryMeta(category: string): CategoryMeta {
  if (CATEGORY_META[category]) return CATEGORY_META[category];
  if (!category) return DEFAULT_CATEGORY_META;
  return { ...DEFAULT_CATEGORY_META, labelKey: null, rawLabel: prettyLabel(category) };
}

/** Display label of a category in the active language. */
export function categoryLabel(meta: CategoryMeta, t: TFunction<'studio'>): string {
  return meta.labelKey ? t(meta.labelKey) : meta.rawLabel;
}

function prettyLabel(category: string): string {
  return category
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}
