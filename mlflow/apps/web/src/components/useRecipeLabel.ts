import { useTranslation } from 'react-i18next';
import type { TrialRecipe } from '@/api/types';

/** "Base", "Automatic" or the variant's name, in the interface language. */
export function useRecipeLabel(): (recipe: TrialRecipe | null | undefined) => string {
  const { t } = useTranslation('runs');
  return (recipe) => {
    if (!recipe || recipe.mode === 'base') return t('recipes.base');
    if (recipe.mode === 'auto') return t('recipes.auto');
    return recipe.name ?? recipe.variant_id ?? t('recipes.base');
  };
}
