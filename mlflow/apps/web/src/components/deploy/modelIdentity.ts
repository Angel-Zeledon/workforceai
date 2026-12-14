import type { TFunction } from 'i18next';
import type { ModelIdentity } from '@/api/types';

/** Recipe name as shown to people: base and auto are translated, a custom one keeps its name. */
export function recipeLabel(t: TFunction<'deploy'>, m: ModelIdentity): string {
  if (m.recipe.mode === 'base') return t('model.recipeBase');
  if (m.recipe.mode === 'auto') return t('model.recipeAuto');
  return m.recipe.name || m.recipe.variant_id || '';
}

/** "Logistic Regression · Auto · v2": the model behind a route, in one line. */
export function modelSummary(t: TFunction<'deploy'>, m: ModelIdentity | null | undefined): string {
  if (!m) return '';
  return [
    m.algorithm?.name,
    t('model.recipeOf', { recipe: recipeLabel(t, m) }),
    m.version != null ? `v${m.version}` : null,
  ]
    .filter(Boolean)
    .join(' · ');
}

/** Plain-text line for a code comment (not translated: it lives in a snippet). */
export function modelComment(m: ModelIdentity | null | undefined): string | null {
  if (!m) return null;
  const algo = m.algorithm ? `${m.algorithm.name} (${m.algorithm.id})` : 'model';
  const rec = m.recipe.mode === 'custom' ? m.recipe.name : m.recipe.mode;
  return `${m.name ?? ''} v${m.version ?? '?'}: ${algo}, recipe ${rec}`.trim();
}
