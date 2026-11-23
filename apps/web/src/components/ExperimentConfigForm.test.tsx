import { afterEach, describe, expect, it } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { i18n } from '@/i18n';
import type { SetupParamSchema } from '@/api/types';
import { ExperimentConfigForm } from './ExperimentConfigForm';

const param = (name: string, description: string, over: Record<string, unknown> = {}) => ({
  name,
  kind: 'int' as const,
  default: null,
  description,
  choices: null,
  minimum: null,
  maximum: null,
  required: false,
  group: 'Data',
  ...over,
});

const schema: SetupParamSchema = {
  task: 'classification',
  groups: ['Data'],
  parameters: [
    param('train_size', 'Fraction of rows used for training; the remainder becomes the holdout used to evaluate the final model.', { kind: 'float' }),
    param('fold', 'Number of CV folds. Higher = more stable metrics, slower runs.', { minimum: 2, maximum: 20 }),
    param('seasonal_period', 'Seasonality length in steps (e.g. 12 for monthly with yearly cycle). None lets the engine auto-detect.'),
    param('some_future_param', 'A parameter a newer engine adds.'),
  ],
};

function mount() {
  return render(
    <ExperimentConfigForm schema={schema} values={{}} onChange={() => {}} rowCount={100} columns={[]} />,
  );
}

afterEach(async () => {
  await i18n.changeLanguage('en');
});

describe('ExperimentConfigForm setup descriptions', () => {
  it('shows the engine text in English', async () => {
    await i18n.changeLanguage('en');
    mount();
    expect(screen.getByText(/Number of CV folds\. Higher/)).toBeInTheDocument();
  });

  it('shows Spanish descriptions under Spanish labels, and a readable label for generic params', async () => {
    await i18n.changeLanguage('es');
    mount();
    await waitFor(() =>
      expect(screen.getByText(/Número de particiones de validación cruzada/)).toBeInTheDocument(),
    );
    expect(screen.queryByText(/Number of CV folds/)).toBeNull();
    expect(screen.getByText(/Fracción de filas usada para entrenar/)).toBeInTheDocument();
    // Generic fallback: translated label + translated description, never the raw name.
    expect(screen.getByText('Período estacional')).toBeInTheDocument();
    expect(screen.getByText(/Longitud de la estacionalidad en pasos/)).toBeInTheDocument();
    expect(screen.queryByText('seasonal_period')).toBeNull();
    // A parameter this build has no label or text for: readable name, server text.
    expect(screen.getByText('Some future param')).toBeInTheDocument();
    expect(screen.getByText('A parameter a newer engine adds.')).toBeInTheDocument();
  });
});
