import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ParameterField } from './ParameterField';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StepWizard } from './StepWizard';
import { setLanguage } from '@/i18n';
import { modelParamKey, stepParamKey } from '@/i18n/hyperparams';
import esHyperparams from '@/i18n/locales/es/hyperparams.json';
import type { ModelParameterCard, PipelineSpecStep, StepCard } from '@/api/types';

const esRf = esHyperparams.models.classification.rf.n_estimators;
const esImputation = esHyperparams.steps.imputation.strategy;

/** Server card for rf's n_estimators; the English is deliberately not the catalogue's. */
function param(over: Partial<ModelParameterCard> = {}): ModelParameterCard {
  return {
    name: 'n_estimators',
    kind: 'int',
    default: 100,
    description: 'Server short text.',
    choices: null,
    minimum: 10,
    maximum: 300,
    required: false,
    group: 'Search space',
    long_description: 'Server long text about trees.',
    valid_range: 'integer ≥ 1',
    effect: { kind: 'numeric', increase: 'Server: more trees.', decrease: 'Server: fewer trees.' },
    ...over,
  };
}

function renderField(p: ModelParameterCard, helpKey: string) {
  return render(
    <ParameterField param={p} value={undefined} hasValue={false} onChange={vi.fn()} helpKey={helpKey} />,
  );
}

afterEach(() => localStorage.clear());

describe('hyperparameter help language', () => {
  it('shows the server English verbatim in English', async () => {
    const user = userEvent.setup();
    renderField(param(), modelParamKey('classification', 'rf', 'n_estimators'));
    await user.hover(screen.getByRole('button', { name: 'About n_estimators' }));
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('Server long text about trees.');
    expect(tip).toHaveTextContent('Allowed: integer ≥ 1');
    expect(tip).toHaveTextContent('Increasing: Server: more trees.');
  });

  it('shows the Spanish catalogue text in Spanish', async () => {
    await act(() => setLanguage('es'));
    const user = userEvent.setup();
    renderField(param(), modelParamKey('classification', 'rf', 'n_estimators'));
    await user.hover(screen.getByRole('button', { name: 'Acerca de n_estimators' }));
    const tip = await screen.findByRole('tooltip');
    await waitFor(() => expect(tip).toHaveTextContent(esRf.what));
    expect(tip).toHaveTextContent(`Permitido: ${esRf.validRange}`);
    expect(tip).toHaveTextContent(`Al aumentarlo: ${esRf.effect.increase}`);
    expect(tip).toHaveTextContent(`Al reducirlo: ${esRf.effect.decrease}`);
    expect(tip).not.toHaveTextContent('Server');
  });

  it('falls back to the server English for a parameter the catalogue lacks', async () => {
    await act(() => setLanguage('es'));
    const user = userEvent.setup();
    renderField(
      param({ name: 'brand_new_knob' }),
      modelParamKey('classification', 'rf', 'brand_new_knob'),
    );
    await user.hover(screen.getByRole('button', { name: 'Acerca de brand_new_knob' }));
    const tip = await screen.findByRole('tooltip');
    expect(tip).toHaveTextContent('Qué es');
    expect(tip).toHaveTextContent('Server long text about trees.');
    expect(tip).not.toHaveTextContent('models.');
  });

  it('translates Pipeline Studio step parameter hints', async () => {
    const card: StepCard = {
      id: 'imputation',
      name: 'Imputation',
      category: 'imputation',
      description: 'Fill missing values.',
      applicable_dtypes: ['any'],
      param_schema: [
        {
          name: 'strategy',
          kind: 'enum',
          default: 'mean',
          description: 'Server imputation hint.',
          choices: ['mean', 'median'],
          minimum: null,
          maximum: null,
          required: false,
          group: 'General',
        },
      ],
      changes_columns: false,
    };
    const step: PipelineSpecStep = { id: 's1', type: 'imputation', columns: [], params: {}, enabled: true };
    const panel = (
      <QueryClientProvider client={new QueryClient()}>
        <StepWizard
          mode="edit"
          initial={step}
          steps={[step]}
          catalog={[card]}
          catalogById={new Map([[card.id, card]])}
          profileColumns={[]}
          ctx={{ isForecast: false, target: null, dateColumn: null }}
          startAt="params"
          onSubmit={vi.fn()}
          onCancel={vi.fn()}
        />
      </QueryClientProvider>
    );
    const user = userEvent.setup();
    const { rerender } = render(panel);
    await user.hover(screen.getByRole('button', { name: 'About strategy' }));
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Server imputation hint.');
    expect(stepParamKey('imputation', 'strategy')).toBe('steps.imputation.strategy');
    await user.unhover(screen.getByRole('button', { name: 'About strategy' }));
    await act(() => setLanguage('es'));
    rerender(panel);
    await user.hover(screen.getByRole('button', { name: 'Acerca de strategy' }));
    await waitFor(() => expect(screen.getByRole('tooltip')).toHaveTextContent(esImputation.description));
  });
});
