/**
 * TrialDetail lifecycle and role gating: delete trial (blocked while
 * promoted), viewer read-only notes, unsaved-notes guard and load retry.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const api = vi.hoisted(() => ({
  trial: vi.fn(),
  get: vi.fn(),
  trials: vi.fn(),
  models: vi.fn(),
  pipeline: vi.fn(),
  access: vi.fn(),
  del: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    trial: api.trial,
    get: api.get,
    trials: api.trials,
    trialPatch: vi.fn(),
    trialPlot: vi.fn().mockResolvedValue({ figure: { data: [], layout: {} } }),
    ensembleOptions: vi.fn().mockResolvedValue({ meta_learners: [] }),
  },
  trialsApi: { delete: api.del },
  describeApi: { models: api.models },
  experimentsApi: { get: vi.fn().mockResolvedValue({ name: 'Iris exp' }) },
  workspacesApi: { get: vi.fn().mockResolvedValue({ name: 'Acme' }) },
  projectsApi: { get: vi.fn().mockResolvedValue({ name: 'Flowers' }) },
  pipelinesApi: { get: api.pipeline },
  projectMembersApi: { access: api.access },
  plotsApi: { registry: vi.fn().mockResolvedValue({ tasks: {} }) },
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));
vi.mock('@/components/PipelineDiagram', () => ({ PipelineDiagram: () => null }));
vi.mock('@/components/deploy/DeployExportPanel', () => ({ DeployExportPanel: () => null }));
vi.mock('@/components/DeployFromPipelineDialog', () => ({ DeployFromPipelineDialog: () => null }));

import { TrialDetail } from './TrialDetail';

class FakeResizeObserver {
  observe() {}
  disconnect() {}
}

const TRIAL = {
  id: 't2',
  run_id: 'r1',
  workspace_id: 'w1',
  model_id: 'rf',
  task: 'classification',
  rank: 2,
  is_best: false,
  is_baseline: false,
  kind: 'compare',
  parent_trial_ids: [],
  has_artifact: true,
  fitted_pipeline_id: null,
  metrics: { Accuracy: 0.9 },
  params: {},
  pipeline_steps: [],
  available_plots: [],
  pipeline_tree: null,
  run_snapshot: { task: 'classification' },
  notes: 'Looks solid.',
  input_schema: null,
  size_bytes: 2048,
  sha256: 'abc',
  stored_path: '/x',
  created_at: '2026-11-01T10:00:00Z',
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/runs/r1/trials/t2']}>
        <Routes>
          <Route path="/runs/:runId/trials/:trialId" element={<TrialDetail />} />
          <Route path="/runs/:runId" element={<div>run-page</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', FakeResizeObserver);
  Object.values(api).forEach((m) => m.mockReset());
  api.trial.mockResolvedValue(TRIAL);
  api.get.mockResolvedValue({
    id: 'r1',
    status: 'succeeded',
    workspace_id: 'w1',
    project_id: 'p',
    experiment_id: 'e',
    snapshot: { task: 'classification' },
  });
  api.models.mockResolvedValue([{ id: 'rf', name: 'Random Forest' }]);
  api.access.mockResolvedValue({ role: 'editor', can_edit: true, can_manage: false });
  api.trials.mockResolvedValue({ run_id: 'r1', items: [{ id: 't2', model_id: 'rf', rank: 2, is_best: false, metrics: {} }] });
  api.pipeline.mockResolvedValue({ id: 'p1', name: 'iris-rf', version: 3, registered_model_id: 'm1' });
});
afterEach(() => vi.unstubAllGlobals());

async function openMenu() {
  await userEvent.click(await screen.findByRole('button', { name: 'More actions' }));
}

describe('<TrialDetail> delete', () => {
  it('asks first, deletes, and returns to the run', async () => {
    api.del.mockResolvedValue(undefined);
    renderPage();
    await openMenu();
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete trial' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(dialog.querySelector('button.btn-danger') as HTMLElement);
    await waitFor(() => expect(api.del).toHaveBeenCalledWith('t2'));
    expect(await screen.findByText('run-page')).toBeInTheDocument();
  });

  it('is disabled while a pipeline still references the trial', async () => {
    api.trial.mockResolvedValue({ ...TRIAL, fitted_pipeline_id: 'p1' });
    renderPage();
    await openMenu();
    expect(await screen.findByRole('menuitem', { name: /Delete trial/ })).toHaveAttribute('aria-disabled', 'true');
  });

  it('shows the localized server refusal (409) and stays on the page', async () => {
    api.del.mockRejectedValue({
      response: {
        status: 409,
        data: { detail: 'x', code: 'trial_is_promoted_to_a_pipeline_un', params: {} },
      },
    });
    renderPage();
    await openMenu();
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete trial' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(dialog.querySelector('button.btn-danger') as HTMLElement);
    expect(await screen.findByText(/un-promote it before deleting/)).toBeInTheDocument();
    expect(screen.queryByText('run-page')).not.toBeInTheDocument();
  });

  it('is not offered to viewers', async () => {
    api.access.mockResolvedValue({ role: 'viewer', can_edit: false, can_manage: false });
    renderPage();
    await openMenu();
    await waitFor(() => expect(api.access).toHaveBeenCalled());
    expect(screen.queryByRole('menuitem', { name: 'Delete trial' })).not.toBeInTheDocument();
  });
});

describe('<TrialDetail> notes and errors', () => {
  it('makes notes read-only for viewers', async () => {
    api.access.mockResolvedValue({ role: 'viewer', can_edit: false, can_manage: false });
    renderPage();
    const notes = await screen.findByLabelText('Notes');
    await waitFor(() => expect(notes).toHaveAttribute('readonly'));
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
    expect(screen.getByText('Your role on this project is read-only.')).toBeInTheDocument();
  });

  it('guards against leaving with unsaved notes', async () => {
    renderPage();
    const notes = await screen.findByLabelText('Notes');
    await waitFor(() => expect(notes).not.toHaveAttribute('readonly'));
    const before = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(before);
    expect(before.defaultPrevented).toBe(false);
    await userEvent.type(notes, ' more');
    expect(screen.getByText('Unsaved changes. Press Save to keep them.')).toBeInTheDocument();
    const dirty = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });

  it('offers Retry when the trial fails to load', async () => {
    api.trial.mockRejectedValueOnce(new Error('boom'));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('button', { name: 'More actions' })).toBeInTheDocument();
  });
});
