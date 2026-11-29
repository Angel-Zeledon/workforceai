/**
 * The "Transformations" row of an algorithm card: which recipe this model
 * trains with (Automatic, the base steps or a variant), what Automatic does
 * for this algorithm, and a way to train the same algorithm again with another
 * recipe.
 */
import { useId } from 'react';
import { Plus } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { ModelSelectionEntry, ModelTraits, RecipeChoice, RecipeVariant } from '@/api/types';
import { InfoTooltip } from '@/components/ui/InfoTooltip';
import { Select } from '@/components/ui/Select';
import {
  autoKind,
  entryRecipe,
  recipeFromValue,
  recipeKey,
  recipeValue,
} from './recipes.helpers';

export interface AlgorithmRecipeProps {
  entry: ModelSelectionEntry;
  /** Algorithm name, for the accessible names. */
  name: string;
  traits: ModelTraits | undefined;
  /** The base steps already scale every numeric column (decided on the screen). */
  baseScales?: boolean;
  variants: RecipeVariant[];
  /** Recipes other entries of this same algorithm already use. */
  taken: string[];
  /** Recipes this algorithm could still be added with (empty: none left). */
  free: RecipeChoice[];
  onChange: (recipe: RecipeChoice) => void;
  onAddAgain: () => void;
  disabled?: boolean;
}

export function AlgorithmRecipe({
  entry,
  name,
  traits,
  baseScales,
  variants,
  taken,
  free,
  onChange,
  onAddAgain,
  disabled,
}: AlgorithmRecipeProps) {
  const { t } = useTranslation('experiments');
  const id = useId();
  const tx = t as unknown as (key: string) => string;
  const recipe = entryRecipe(entry);
  const legacy = entry.recipe === undefined;
  const variantName = (variantId: string | undefined) =>
    variants.find((v) => v.id === variantId)?.name ?? t('algorithms.recipe.missing');

  const label =
    recipe.mode === 'auto'
      ? t('algorithms.recipe.auto')
      : recipe.mode === 'custom'
        ? variantName(recipe.variant_id)
        : t('algorithms.recipe.base');
  const detail =
    recipe.mode === 'auto'
      ? ` · ${t(`algorithms.recipe.autoDetail.${autoKind(traits, baseScales)}`)}`
      : '';
  const reason = traits && traits.reason ? traits.reason : 'not_assessed';
  const reasonKnown = ['distance_based', 'margin_based', 'gradient_based', 'regularised', 'tree_splits', 'scale_free', 'non_negative_input', 'not_assessed'].includes(reason);

  const options = [
    { value: 'auto', label: t('algorithms.recipe.auto') },
    { value: 'base', label: t('algorithms.recipe.base') },
    ...variants.map((v) => ({ value: `custom:${v.id}`, label: v.name })),
  ].map((o) => ({
    ...o,
    disabled: o.value !== recipeValue(recipe) && taken.includes(o.value),
  }));
  // A variant that no longer exists must still show as chosen.
  if (recipe.mode === 'custom' && !variants.some((v) => v.id === recipe.variant_id)) {
    options.push({ value: recipeKey(recipe), label: label, disabled: false });
  }

  return (
    <div className="border-t border-[#f1f1f3] px-3.5 py-2.5 dark:border-ink-800" data-testid="algorithm-recipe">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <p id={`${id}-line`} className="min-w-0 flex-1 basis-56 text-[12.5px] text-ink-700 dark:text-ink-200">
          <span className="font-medium">{t('algorithms.recipe.title')}:</span> {label}
          {detail}
        </p>
        <div className="flex items-center gap-1.5">
          <label htmlFor={id} className="sr-only">
            {t('algorithms.recipe.selectAria', { name })}
          </label>
          <Select
            id={id}
            aria-describedby={`${id}-line`}
            className="w-44 max-w-full"
            value={recipeValue(recipe)}
            options={options}
            disabled={disabled}
            onChange={(v) => onChange(recipeFromValue(v))}
          />
          <InfoTooltip label={t('algorithms.recipe.whyAria', { name })}>
            <span className="block">
              {tx(`algorithms.recipe.reason.${reasonKnown ? reason : 'not_assessed'}`)}
            </span>
          </InfoTooltip>
        </div>
      </div>
      {legacy && (
        <p className="mt-1.5 text-[12px] text-ink-500 dark:text-ink-400" data-testid="recipe-legacy-hint">
          {t('algorithms.recipe.legacyHint')}
        </p>
      )}
      <button
        type="button"
        onClick={onAddAgain}
        disabled={disabled || free.length === 0}
        title={free.length === 0 ? t('algorithms.recipe.noneLeft') : undefined}
        className="mt-1.5 inline-flex items-center gap-1 rounded-md text-[12.5px] font-medium text-accent-600 hover:text-accent-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 disabled:cursor-not-allowed disabled:opacity-50 dark:text-accent-400"
      >
        <Plus className="h-3.5 w-3.5" aria-hidden />
        {t('algorithms.recipe.addAgain')}
        <span className="sr-only"> {name}</span>
      </button>
    </div>
  );
}
