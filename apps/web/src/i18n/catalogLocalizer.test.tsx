import { afterEach, describe, expect, it } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { OperationPicker } from '@/components/OperationPicker';
import { boardRows, operationOptions } from '@/components/columnBoard.helpers';
import { useOpText } from '@/components/useOpText';
import type { DatasetColumn } from '@/api/endpoints';
import { AlgorithmList } from '@/components/AlgorithmList';
import { setLanguage } from '@/i18n';
import { localizeStepCard } from '@/i18n/hyperparams';
import enHyperparams from '@/i18n/locales/en/hyperparams.json';
import enStudio from '@/i18n/locales/en/studio.json';
import esStudio from '@/i18n/locales/es/studio.json';
import esHyperparams from '@/i18n/locales/es/hyperparams.json';
import type { ModelCard, StepCard } from '@/api/types';

const card = (over: Partial<StepCard>): StepCard => ({
  id: 'date_extraction',
  name: 'Date Extraction',
  category: 'datetime',
  description: 'Derives year/month columns.',
  applicable_dtypes: ['any'],
  param_schema: [],
  changes_columns: true,
  ...over,
});

const COLUMN: DatasetColumn = {
  name: 'when',
  dtype: 'object',
  kind: 'datetime',
  missing: 0,
  missing_pct: 0,
  unique: 3,
  cardinality_pct: 0.1,
  is_constant: false,
  is_id_like: false,
  stats: null,
  histogram: [],
  top_values: [],
  sample_values: [],
};

/** The picker lists the operations of a column. */
function renderCatalog(catalog: StepCard[]) {
  const ctx = { isForecast: false, target: null, dateColumn: null };
  const Host = () => {
    const byId = new Map(catalog.map((c) => [c.id, c]));
    return (
      <OperationPicker
        title="when"
        options={operationOptions(boardRows([COLUMN], [], byId, ctx), catalog, byId, ctx)}
        recommended={[]}
        total={1}
        text={useOpText(byId)}
        onPick={() => undefined}
        onClose={() => undefined}
      />
    );
  };
  return render(<Host />);
}

afterEach(async () => {
  await act(() => setLanguage('en'));
});

describe('step catalogue localisation', () => {
  it('has a Spanish name and description for every step the engine lists', () => {
    for (const id of Object.keys(enHyperparams.stepCards)) {
      const es = (esHyperparams.stepCards as Record<string, { name: string; description: string }>)[id];
      expect(es?.name, id).toBeTruthy();
      expect(es?.description, id).toBeTruthy();
    }
  });

  it('localizeStepCard falls back field by field to the server English', () => {
    const c = card({});
    expect(localizeStepCard(c, undefined)).toBe(c);
    expect(localizeStepCard(c, { name: 'Extracción' })).toMatchObject({
      name: 'Extracción',
      description: 'Derives year/month columns.',
    });
  });

  it('shows the plain name of a known step, and the server English of an unknown one', () => {
    renderCatalog([card({}), card({ id: 'brand_new_step', name: 'Brand New', description: 'Server only.' })]);
    expect(screen.getByText('Split into date parts')).toBeInTheDocument();
    expect(screen.getByText('Brand New')).toBeInTheDocument();
    expect(screen.getByText('Server only.')).toBeInTheDocument();
  });

  it('shows Spanish names under Spanish, English for steps it does not know', async () => {
    await act(() => setLanguage('es'));
    renderCatalog([card({}), card({ id: 'brand_new_step', name: 'Brand New', description: 'Server only.' })]);
    await waitFor(() => expect(screen.getByText('Separar la fecha en partes')).toBeInTheDocument());
    expect(screen.getByText(/^A\u00f1o, mes, d\u00eda/)).toBeInTheDocument();
    expect(screen.getByText('Brand New')).toBeInTheDocument();
  });

  it('has a plain name and a line of help, in both languages, for every step the engine lists', () => {
    for (const id of Object.keys(enHyperparams.stepCards)) {
      const keys =
        id === 'imputation'
          ? ['mean', 'median', 'most_frequent', 'constant'].map((s) => `imputation_${s}`)
          : [id];
      for (const key of keys) {
        for (const ops of [enStudio.ops, esStudio.ops] as Array<Record<string, { name: string; what: string }>>) {
          expect(ops[key]?.name, key).toBeTruthy();
          expect(ops[key]?.what, key).toBeTruthy();
        }
      }
    }
  });

  it('translates algorithm family headers under Spanish', async () => {
    await act(() => setLanguage('es'));
    const models = [
      { id: 'rf', name: 'Random Forest', family: 'Trees & ensembles', is_available: true },
      { id: 'knn', name: 'KNN', family: 'Neighbors', is_available: true },
    ] as ModelCard[];
    render(
      <AlgorithmList task="classification" models={models} selectedIds={[]} onToggle={() => undefined} />,
    );
    await waitFor(() => expect(screen.getByText('Árboles y ensambles')).toBeInTheDocument());
    expect(screen.getByText('Vecinos')).toBeInTheDocument();
  });
});
