/** The recipe a model trained with, as a small label (and the text of it). */
import { useTranslation } from 'react-i18next';
import type { TrialRecipe } from '@/api/types';
import { useRecipeLabel } from './useRecipeLabel';

export function RecipeChip({ recipe }: { recipe: TrialRecipe | null | undefined }) {
  const { t } = useTranslation('runs');
  const label = useRecipeLabel()(recipe);
  return (
    <span
      data-testid="recipe-chip"
      aria-label={t('recipes.chipAria', { name: label })}
      className="ml-1.5 inline-block max-w-[12rem] truncate rounded-full border border-ink-200 bg-ink-50 px-2 py-0.5 align-middle text-[11.5px] font-medium text-ink-700 dark:border-ink-700 dark:bg-ink-800 dark:text-ink-200"
    >
      {label}
    </span>
  );
}
