import { afterEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { i18n } from '@/i18n';
import { RecipeApplied } from './RecipeApplied';
import { RecipeChip } from './RecipeChip';

describe('<RecipeApplied>', () => {
  afterEach(async () => {
    await i18n.changeLanguage('en');
  });

  it('lists, in order, what was applied including the automatic notes', () => {
    const { container } = render(
      <RecipeApplied
        recipe={{
          mode: 'auto',
          name: 'Automatic',
          applied: [
            { kind: 'fill_missing', columns: ['age'] },
            { kind: 'step', type: 'one_hot_encoding', step_id: 's1', columns: ['city'] },
            { kind: 'auto_scale', columns: ['age', 'income'] },
          ],
          notes: [
            { code: 'recipe_scaling_added', params: { reason: 'distance_based' } },
            { code: 'recipe_base_used' },
          ],
        }}
      />,
    );
    const items = [...container.querySelectorAll('ol > li')].map((i) => i.textContent);
    expect(items).toEqual([
      'Filled missing values in age',
      'One hot encoding on city',
      'Automatic: standardised age, income',
    ]);
    expect(
      screen.getByText('Standardising was added because this algorithm is sensitive to scale.'),
    ).toBeInTheDocument();
    expect(screen.queryByText('The base steps were used as they are.')).not.toBeInTheDocument();
    expect(screen.getByText(/Transformations: Automatic/)).toBeInTheDocument();
  });

  const NOTHING_SCALED = {
    mode: 'auto' as const,
    name: 'Automatic',
    applied: [{ kind: 'auto_scale', columns: [] }],
    notes: [{ code: 'recipe_scaling_added', params: { reason: 'distance_based' } }],
  };

  it('says the base already scales when the scaling stage found nothing to do', () => {
    render(<RecipeApplied recipe={NOTHING_SCALED} />);
    expect(screen.getByText(/nothing to standardise, the base steps already scale/)).toBeInTheDocument();
    expect(screen.getByText('Nothing was added: the base steps already scale every numeric column.')).toBeInTheDocument();
    expect(screen.queryByText(/sensitive to scale/)).not.toBeInTheDocument();
  });

  it('says it in Spanish too', async () => {
    await i18n.changeLanguage('es');
    render(<RecipeApplied recipe={NOTHING_SCALED} />);
    expect(screen.getByText('No se añadió nada: los pasos base ya escalan todas las columnas numéricas.')).toBeInTheDocument();
    expect(screen.getByText(/nada que estandarizar/)).toBeInTheDocument();
  });

  it('says so when nothing was recorded, and renders nothing without a recipe', () => {
    const { rerender, container } = render(<RecipeApplied recipe={{ mode: 'base' }} />);
    expect(screen.getByText('No details were recorded for this model.')).toBeInTheDocument();
    rerender(<RecipeApplied recipe={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('<RecipeChip>', () => {
  it('shows Base, Automatic or the variant name', () => {
    const { rerender } = render(<RecipeChip recipe={{ mode: 'auto' }} />);
    expect(screen.getByTestId('recipe-chip')).toHaveTextContent('Automatic');
    rerender(<RecipeChip recipe={{ mode: 'custom', variant_id: 'a', name: 'Robust scaling' }} />);
    expect(screen.getByTestId('recipe-chip')).toHaveTextContent('Robust scaling');
    rerender(<RecipeChip recipe={undefined} />);
    expect(screen.getByTestId('recipe-chip')).toHaveTextContent('Base');
  });
});
