/**
 * Model detail: exactly what was applied to the data before this model saw it,
 * in order, including what Automatic added or removed and why.
 */
import { useTranslation } from 'react-i18next';
import type { AppliedStep, TrialRecipe } from '@/api/types';
import { useRecipeLabel } from './useRecipeLabel';

const MAX_COLUMNS = 8;

function columnsText(columns: string[] | undefined, more: (n: number) => string): string {
  const list = columns ?? [];
  if (list.length <= MAX_COLUMNS) return list.join(', ');
  return `${list.slice(0, MAX_COLUMNS).join(', ')} ${more(list.length - MAX_COLUMNS)}`;
}

const humanType = (type: string) => {
  const text = type.replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

export function RecipeApplied({ recipe }: { recipe: TrialRecipe | null | undefined }) {
  const { t } = useTranslation('runs');
  const label = useRecipeLabel();
  if (!recipe) return null;
  const tx = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  const more = (n: number) => `+${n}`;

  const line = (a: AppliedStep): string => {
    const columns = columnsText(a.columns, more);
    switch (a.kind) {
      case 'fill_missing':
        return columns
          ? tx('recipes.applied.fill_missing', { columns })
          : tx('recipes.applied.fill_missing_none');
      case 'step':
        return columns
          ? tx('recipes.applied.step', { type: humanType(a.type ?? ''), columns })
          : tx('recipes.applied.step_nocols', { type: humanType(a.type ?? '') });
      case 'auto_prepare':
        return tx('recipes.applied.auto_prepare');
      case 'auto_scale':
        return columns
          ? tx('recipes.applied.auto_scale', { columns })
          : tx('recipes.applied.auto_scale_none');
      case 'auto_non_negative':
        return tx('recipes.applied.auto_non_negative', { columns });
      default:
        return tx('recipes.applied.other', { kind: humanType(a.kind) });
    }
  };

  const applied = recipe.applied ?? [];
  // Fitted facts beat the plan: the scaling stage ran but found nothing left to scale.
  const scaledNothing = applied.some((a) => a.kind === 'auto_scale' && (a.columns ?? []).length === 0);
  const notes = (recipe.notes ?? [])
    .filter((n) => n.code !== 'recipe_base_used')
    .map((n) => (n.code === 'recipe_scaling_added' && scaledNothing ? { ...n, code: 'recipe_scaling_already' } : n));
  return (
    <section
      aria-labelledby="recipe-applied-title"
      data-testid="recipe-applied"
      className="mb-4 rounded-xl border border-ink-200 bg-white p-4 dark:border-ink-800 dark:bg-ink-900"
    >
      <h2 id="recipe-applied-title" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('recipes.applied.title')}
      </h2>
      <p className="mt-0.5 text-[12.5px] text-ink-600 dark:text-ink-300">
        {tx('recipes.applied.recipe', { name: label(recipe) })}. {t('recipes.applied.lead')}
      </p>
      {applied.length === 0 ? (
        <p className="mt-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('recipes.applied.empty')}</p>
      ) : (
        <ol className="mt-2 list-decimal space-y-1 pl-5 text-[13px] text-ink-800 dark:text-ink-100">
          {applied.map((a, i) => (
            <li key={`${a.kind}-${a.step_id ?? i}`}>{line(a)}</li>
          ))}
        </ol>
      )}
      {notes.length > 0 && (
        <div className="mt-3">
          <h3 className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
            {t('recipes.applied.notesTitle')}
          </h3>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[12.5px] text-ink-600 dark:text-ink-300">
            {notes.map((n) => (
              <li key={n.code}>{tx(`recipes.applied.notes.${n.code}`, { defaultValue: n.code })}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
