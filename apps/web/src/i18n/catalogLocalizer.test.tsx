import { afterEach, describe, expect, it } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StepWizard } from '@/components/StepWizard';
import { AlgorithmList } from '@/components/AlgorithmList';
import { setLanguage } from '@/i18n';
import { localizeStepCard } from '@/i18n/hyperparams';
import enHyperparams from '@/i18n/locales/en/hyperparams.json';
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

/** The wizard's transformation slide lists the catalogue. */
function renderCatalog(catalog: StepCard[]) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <StepWizard
        mode="add"
        initial={null}
        steps={[]}
        catalog={catalog}
        catalogById={new Map(catalog.map((c) => [c.id, c]))}
        profileColumns={[]}
        ctx={{ isForecast: false, target: null, dateColumn: null }}
        startAt="transform"
        onSubmit={() => undefined}
        onCancel={() => undefined}
      />
    </QueryClientProvider>,
  );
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

  it('shows server English under English', () => {
    renderCatalog([card({})]);
    expect(screen.getByText('Date Extraction')).toBeInTheDocument();
  });

  it('shows Spanish step names and descriptions under Spanish, English for unknown steps', async () => {
    await act(() => setLanguage('es'));
    const catalog = [card({}), card({ id: 'brand_new_step', name: 'Brand New', description: 'Server only.' })];
    renderCatalog(catalog);
    await waitFor(() => expect(screen.getByText('Extracción de fechas')).toBeInTheDocument());
    expect(screen.getByText(/año\/mes\/día/)).toBeInTheDocument();
    expect(screen.getByText('Brand New')).toBeInTheDocument();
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
