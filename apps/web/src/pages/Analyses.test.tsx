import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Analyses } from './Analyses';

vi.setConfig({ testTimeout: 30_000 });

const api = vi.hoisted(() => ({
  forProject: vi.fn(),
  get: vi.fn(),
  results: vi.fn(),
  runOnce: vi.fn(),
  create: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
  run: vi.fn(),
  dsList: vi.fn(),
  profile: vi.fn(),
  canEdit: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  analysesApi: {
    forProject: api.forProject,
    get: api.get,
    results: api.results,
    runOnce: api.runOnce,
    create: api.create,
    patch: api.patch,
    delete: api.delete,
    run: api.run,
  },
  dataSourcesApi: { list: api.dsList, profile: api.profile },
}));
vi.mock('@/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ canEdit: api.canEdit.value, canManage: false, access: undefined }),
}));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => <div /> }));

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.search}</div>;
}

function renderPage(initial = '/workspaces/w1/projects/p1/analyses') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(qc, 'invalidateQueries');
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route
            path="/workspaces/:wsId/projects/:projectId/analyses"
            element={
              <>
                <Analyses />
                <Where />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { invalidate };
}

const ANALYSIS = {
  id: 'a1',
  name: 'Height by arm',
  kind: 'ttest',
  params: {},
  data_source_id: 'd1',
  created_at: null,
  created_by: 'u',
  project_id: 'p1',
  description: null,
};

beforeEach(() => {
  Object.values(api).forEach((f) => typeof f === 'function' && 'mockReset' in f && f.mockReset());
  api.canEdit.value = true;
  api.forProject.mockResolvedValue([]);
  api.results.mockResolvedValue([]);
  api.dsList.mockResolvedValue([
    { id: 'd1', name: 'trial.xlsx', kind: 'excel_upload' },
    { id: 'd2', name: 'notes', kind: 'http' },
  ]);
  api.profile.mockResolvedValue({ columns: [{ name: 'arm' }, { name: 'height' }] });
});

describe('Analyses list', () => {
  it('shows a localised error with Retry instead of a blank list', async () => {
    api.forProject.mockRejectedValueOnce(new Error('boom'));
    renderPage();
    expect(await screen.findByText('Could not load the saved analyses')).toBeInTheDocument();
    api.forProject.mockResolvedValueOnce([ANALYSIS]);
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Height by arm')).toBeInTheDocument();
  });

  it('keeps the mode in the URL so Back and refresh keep the view', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Two-sample t-test' }));
    expect(screen.getByTestId('where')).toHaveTextContent('mode=new');
    expect(screen.getByTestId('where')).toHaveTextContent('kind=ttest');
  });

  it('disables starting an analysis for viewers', async () => {
    api.canEdit.value = false;
    renderPage();
    expect(await screen.findByText(/view-only access/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Two-sample t-test' })).toBeDisabled();
  });
});

describe('Analysis wizard', () => {
  it('lists non-CSV sources, picks columns from the profile and explains a disabled Preview', async () => {
    const { invalidate } = renderPage('/workspaces/w1/projects/p1/analyses?mode=new&kind=ttest');
    const preview = await screen.findByRole('button', { name: 'Preview' });
    expect(preview).toBeDisabled();
    expect(screen.getByTestId('wizard-reason')).toHaveTextContent('Pick a data source to continue.');

    const source = screen.getByLabelText('Data source');
    expect(await within(source).findByRole('option', { name: 'trial.xlsx' })).toBeInTheDocument();
    expect(within(source).queryByRole('option', { name: 'notes' })).toBeNull();
    await userEvent.selectOptions(source, 'd1');

    await screen.findAllByRole('option', { name: 'arm' });
    const group = screen.getByLabelText('Grouping column');
    expect(group.tagName).toBe('SELECT');
    expect(screen.getByTestId('wizard-reason')).toHaveTextContent('Complete: Grouping column, Measure column.');
    await userEvent.selectOptions(group, 'arm');
    await userEvent.selectOptions(screen.getByLabelText('Measure column'), 'height');
    await waitFor(() => expect(preview).toBeEnabled());

    api.runOnce.mockResolvedValue({ kind: 'ttest', result: { test_statistic: 2, p_value: 0.01, table: [] } });
    await userEvent.click(preview);
    await waitFor(() =>
      expect(api.runOnce).toHaveBeenCalledWith({
        kind: 'ttest',
        params: { grouping_column: 'arm', measure_column: 'height' },
        data_source_id: 'd1',
      }),
    );

    // Save needs a name; then the saved list is invalidated and the result opens.
    expect(screen.getByTestId('wizard-reason')).toHaveTextContent('Give the analysis a name to save it.');
    await userEvent.type(screen.getByLabelText('Name'), 'My test');
    api.create.mockResolvedValue({ ...ANALYSIS, id: 'a9' });
    api.get.mockResolvedValue({ ...ANALYSIS, id: 'a9' });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('mode=result'));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['analyses', 'for-project', 'p1'] });
  });

  it('shows a localised message when the preview or save fails', async () => {
    renderPage('/workspaces/w1/projects/p1/analyses?mode=new&kind=ttest');
    await screen.findByRole('option', { name: 'trial.xlsx' });
    await userEvent.selectOptions(screen.getByLabelText('Data source'), 'd1');
    await screen.findAllByRole('option', { name: 'arm' });
    await userEvent.selectOptions(screen.getByLabelText('Grouping column'), 'arm');
    await userEvent.selectOptions(screen.getByLabelText('Measure column'), 'height');
    api.runOnce.mockRejectedValue({
      response: { status: 400, data: { detail: 'x', code: 'analysis_column_not_found', params: { column: 'arm' } } },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("Column 'arm' was not found in the data.");

    await userEvent.type(screen.getByLabelText('Name'), 'n');
    api.create.mockRejectedValue(new Error('disk full'));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('disk full');
  });
});

describe('Analysis result', () => {
  beforeEach(() => {
    api.get.mockResolvedValue(ANALYSIS);
    api.results.mockResolvedValue([
      {
        run_id: 'r1',
        started_at: null,
        duration_ms: 12,
        metrics: {
          test_statistic: 2.5,
          p_value: 0.012,
          effect_size: 0.4,
          effect_size_name: 'cohens_d',
          ci_low: null,
          ci_high: null,
          table: [{ group: 'A', n: 12, mean: 1.5 }],
          interpretation: 'Reject H0 at alpha=0.05 (p=0.012). Mean difference = 1 (Cohen\'s d = 0.4).',
          interpretation_code: 'ttest',
          interpretation_params: { verdict: 'reject', alpha: 0.05, p: 0.012, diff: 1, d: 0.4 },
          figure: null,
          extra: {},
        },
      },
    ]);
  });
  const URL = '/workspaces/w1/projects/p1/analyses?mode=result&id=a1';

  it('translates the code, effect size name and table headers; no wrong-kind flash while loading', async () => {
    renderPage(URL);
    expect(screen.queryByText(/Two-sample t-test/)).toBeNull();
    expect(await screen.findByText(/Statistically significant at α = 0.05/)).toBeInTheDocument();
    expect(screen.getByText("Cohen's d")).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Mean' })).toBeInTheDocument();
  });

  it('shows an error card with Retry when the results fail', async () => {
    api.results.mockRejectedValueOnce(new Error('nope'));
    renderPage(URL);
    expect(await screen.findByText('Could not load the results')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('deletes after confirmation and returns to the list', async () => {
    api.delete.mockResolvedValue(undefined);
    const { invalidate } = renderPage(URL);
    await userEvent.click(await screen.findByRole('button', { name: 'Analysis actions' }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Delete' }));
    expect(api.delete).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('a1'));
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^$/));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['analyses', 'for-project', 'p1'] });
  });

  it('renames through the menu', async () => {
    api.patch.mockResolvedValue({ ...ANALYSIS, name: 'New name' });
    renderPage(URL);
    await userEvent.click(await screen.findByRole('button', { name: 'Analysis actions' }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Rename' }));
    const input = await screen.findByLabelText('Name');
    await userEvent.clear(input);
    await userEvent.type(input, 'New name');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('a1', { name: 'New name' }));
  });

  it('hides Run again and the menu from viewers', async () => {
    api.canEdit.value = false;
    renderPage(URL);
    await screen.findByText(/Statistically significant/);
    expect(screen.queryByRole('button', { name: 'Run again' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Analysis actions' })).toBeNull();
  });
});
