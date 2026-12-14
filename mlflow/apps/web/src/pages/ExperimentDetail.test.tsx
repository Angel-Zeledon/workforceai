/**
 * The experiment page: the "New run" dialog is reachable from the header
 * (editors only), delete is a typed-name confirmation for managers, and load
 * errors can be retried.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const api = vi.hoisted(() => ({
  expGet: vi.fn(),
  expRemove: vi.fn(),
  runs: vi.fn(),
  submit: vi.fn(),
  sources: vi.fn(),
  access: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  experimentsApi: { get: api.expGet, remove: api.expRemove },
  runsApi: { listForExperiment: api.runs, submit: api.submit },
  dataSourcesApi: { list: api.sources },
  describeApi: {
    models: () =>
      Promise.resolve([
        { id: 'xgb', name: 'XGBoost', is_available: false },
        { id: 'lr', name: 'Logistic Regression', is_available: true },
      ]),
  },
  projectMembersApi: { access: api.access },
  workspacesApi: { get: () => Promise.resolve({ id: 'w1', name: 'Studio demo' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p1', name: 'Juice demo', tags: [] }) },
}));
vi.mock('@/components/CommentsPanel', () => ({ CommentsPanel: () => <div>comments-panel</div> }));

import { ExperimentDetail } from './ExperimentDetail';

const EXPERIMENT = {
  id: 'e1',
  name: 'Churn model',
  task: 'classification',
  target: 'churn',
  setup_params: {},
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/projects/p1/experiments/e1']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/experiments/:experimentId" element={<ExperimentDetail />} />
          <Route path="/workspaces/:wsId/projects/:projectId" element={<div>project-home</div>} />
          <Route path="/runs/:runId" element={<div>run-page</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  Object.values(api).forEach((m) => m.mockReset());
  api.expGet.mockResolvedValue(EXPERIMENT);
  api.runs.mockResolvedValue([]);
  api.sources.mockResolvedValue([
    { id: 'ds1', name: 'customers.csv', kind: 'csv_upload' },
    { id: 'ds2', name: 'sales.parquet', kind: 'parquet_upload' },
    { id: 'ds3', name: 'warehouse', kind: 'postgres' },
  ]);
  api.access.mockResolvedValue({ can_edit: true, can_manage: true });
});

describe('<ExperimentDetail> new run', () => {
  it('opens the dialog from the header button and submits a run on the chosen source', async () => {
    api.submit.mockResolvedValue({ id: 'run9' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New run' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByLabelText('Plan')).toBeInTheDocument();
    // Non-CSV sources are not listed, and the dialog says why.
    expect(within(dialog).getByText('Only CSV sources can be trained for now (2 sources hidden)')).toBeInTheDocument();
    expect(within(dialog).queryByRole('option', { name: 'sales.parquet' })).not.toBeInTheDocument();
    await waitFor(() => expect(within(dialog).getByLabelText('Data source')).toHaveValue('ds1'));
    await userEvent.click(within(dialog).getByRole('button', { name: 'Submit run' }));
    await waitFor(() =>
      expect(api.submit).toHaveBeenCalledWith('e1', { plan: 'compare', model_id: null, data_source_id: 'ds1' }),
    );
    expect(await screen.findByText('run-page')).toBeInTheDocument();
  });

  it('plan "create" defaults to the first available model, not a hard-coded one', async () => {
    api.submit.mockResolvedValue({ id: 'run9' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New run' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.selectOptions(within(dialog).getByLabelText('Plan'), 'create');
    await waitFor(() => expect(within(dialog).getByLabelText('Model')).toHaveValue('lr'));
  });

  it('hides New run from viewers and while the role is unknown', async () => {
    api.access.mockResolvedValue({ can_edit: false, can_manage: false });
    renderPage();
    await screen.findByRole('heading', { level: 1, name: 'Churn model' });
    await waitFor(() => expect(api.access).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: 'New run' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'More actions' })).not.toBeInTheDocument();
  });
});

describe('<ExperimentDetail> delete', () => {
  async function openDeleteDialog() {
    await userEvent.click(await screen.findByRole('button', { name: 'More actions' }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Delete experiment' }));
    return screen.findByRole('dialog');
  }

  it('needs the experiment name typed before it deletes, then returns to the project', async () => {
    api.expRemove.mockResolvedValue(undefined);
    renderPage();
    const dialog = await openDeleteDialog();
    const confirm = within(dialog).getByRole('button', { name: 'Delete experiment' });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText('Type Churn model to confirm'), 'Churn model');
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    await waitFor(() => expect(api.expRemove).toHaveBeenCalledWith('p1', 'e1'));
    expect(await screen.findByText('project-home')).toBeInTheDocument();
  });

  it('is only offered to project managers', async () => {
    api.access.mockResolvedValue({ can_edit: true, can_manage: false });
    renderPage();
    await screen.findByRole('button', { name: 'New run' });
    expect(screen.queryByRole('button', { name: 'More actions' })).not.toBeInTheDocument();
  });

  it('shows the server error and keeps the dialog open when deleting fails', async () => {
    api.expRemove.mockRejectedValue(new Error('boom'));
    renderPage();
    const dialog = await openDeleteDialog();
    await userEvent.type(within(dialog).getByLabelText('Type Churn model to confirm'), 'Churn model');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete experiment' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByText('project-home')).not.toBeInTheDocument();
  });
});

describe('<ExperimentDetail> errors and labels', () => {
  it('offers Retry when the runs fail to load', async () => {
    api.runs.mockRejectedValueOnce(new Error('boom'));
    api.runs.mockResolvedValue([]);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('No runs yet')).toBeInTheDocument();
  });

  it('names the plan in words in the runs table', async () => {
    api.runs.mockResolvedValue([
      {
        id: 'r1',
        status: 'succeeded',
        snapshot: { plan: 'compare', data_source_id: 'ds1' },
        duration_ms: 1000,
        created_at: '2026-11-01T10:00:00Z',
      },
    ]);
    renderPage();
    expect(await screen.findByText('Compare models')).toBeInTheDocument();
    expect(screen.queryByText('compare')).not.toBeInTheDocument();
  });
});
