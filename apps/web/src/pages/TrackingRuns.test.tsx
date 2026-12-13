import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { TrackingRuns } from './TrackingRuns';

const search = vi.fn();
const children = vi.fn();
const experiments = vi.fn();
const deleteRun = vi.fn();
const restoreRun = vi.fn();
const access = vi.fn();
vi.mock('@/api/tracking', () => ({
  trackingV2Api: {
    search: (...a: unknown[]) => search(...a),
    children: (...a: unknown[]) => children(...a),
    experiments: (...a: unknown[]) => experiments(...a),
    deleteRun: (...a: unknown[]) => deleteRun(...a),
    restoreRun: (...a: unknown[]) => restoreRun(...a),
  },
}));
vi.mock('@/api/endpoints', () => ({
  projectMembersApi: { access: (...a: unknown[]) => access(...a) },
}));
vi.mock('@/api/client', async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  errorMessage: (e: unknown) => `E:${(e as { response?: { data?: { code?: string } } })?.response?.data?.code ?? 'unknown'}`,
}));

const base = {
  experiment_id: 'e1',
  finished_at: null,
  duration_ms: 60000,
  parent_run_id: null,
  created_by: 'u1',
  tags: {},
  started_at: '2026-11-30T10:00:00Z',
  status: 'succeeded',
};
const R1 = { ...base, id: 'r1', name: 'baseline', params: { optimizer: 'adam' }, metrics: { loss: 0.3, 'val loss': 0.4 } };
const R2 = { ...base, id: 'r2', name: 'wider', params: { optimizer: 'adam' }, metrics: { loss: 0.1 } };
const R3 = { ...base, id: 'r3', name: 'sgd-run', status: 'failed', params: { optimizer: 'sgd' }, metrics: { loss: 0.5 } };
const page = (runs: unknown[], next: string | null = null) => ({ runs, next_page_token: next, total: runs.length });

function renderPage(url = '/workspaces/w1/projects/p1/tracking') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/tracking" element={<TrackingRuns />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const lastBody = () => search.mock.calls[search.mock.calls.length - 1]![0] as Record<string, unknown>;

describe('TrackingRuns', () => {
  beforeEach(() => {
    localStorage.clear();
    search.mockReset().mockResolvedValue(page([R1, R2, R3]));
    children.mockReset().mockResolvedValue(page([{ ...base, id: 'c1', name: 'fold-1', parent_run_id: 'r1', params: {}, metrics: {} }]));
    experiments.mockReset().mockResolvedValue([{ id: 'e1', project_id: 'p1', name: 'tuning', runs: 3 }]);
    deleteRun.mockReset().mockResolvedValue(undefined);
    restoreRun.mockReset().mockResolvedValue(undefined);
    access.mockReset().mockResolvedValue({ can_edit: true, can_manage: false });
  });

  it('searches the project with the default request and lists the runs', async () => {
    renderPage();
    expect(await screen.findByRole('link', { name: 'baseline' })).toHaveAttribute('href', '/runs/r1');
    expect(lastBody()).toEqual({
      project_id: 'p1',
      max_results: 50,
      view: 'active',
      include: ['params', 'tags', 'metrics'],
    });
    expect(screen.getByText('Showing 3 of 3 runs')).toBeInTheDocument();
  });

  it('sends the typed filter plus the quick chips, joined with AND', async () => {
    renderPage();
    await screen.findByText('baseline');
    await userEvent.type(screen.getByRole('textbox', { name: /Filter/ }), 'metrics.loss < 0.3');
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(lastBody().filter).toBe('metrics.loss < 0.3'));
    await userEvent.click(screen.getByRole('button', { name: 'Failed' }));
    await userEvent.click(screen.getByRole('button', { name: 'Only parent runs' }));
    await waitFor(() =>
      expect(lastBody().filter).toBe("metrics.loss < 0.3 AND attributes.status = 'failed' AND attributes.parent_run_id IS NULL"),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Running' }));
    await waitFor(() =>
      expect(String(lastBody().filter)).toContain("attributes.status IN ('failed', 'running')"),
    );
  });

  it('shows the coded error of an invalid filter next to the filter box', async () => {
    search.mockRejectedValue({ response: { data: { code: 'tracking_search_invalid', params: { position: 3 } } } });
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('E:tracking_search_invalid');
    expect(screen.getByRole('textbox', { name: /Filter/ })).toHaveAttribute('aria-invalid', 'true');
  });

  it('sorts by a header: ascending, descending, then the default order', async () => {
    renderPage();
    await screen.findByText('baseline');
    const head = () => screen.getByRole('button', { name: 'Duration' });
    await userEvent.click(head());
    await waitFor(() => expect(lastBody().order_by).toEqual(['attributes.duration ASC']));
    await userEvent.click(head());
    await waitFor(() => expect(lastBody().order_by).toEqual(['attributes.duration DESC']));
    await userEvent.click(head());
    await waitFor(() => expect(lastBody()).not.toHaveProperty('order_by'));
  });

  it('adds a metric column from the chooser, remembers it per experiment and sorts by it', async () => {
    renderPage();
    await screen.findByText('baseline');
    await userEvent.click(screen.getByRole('button', { name: /^Columns/ }));
    const chooser = screen.getByRole('group', { name: 'Choose columns' });
    await userEvent.click(within(chooser).getByRole('checkbox', { name: 'val loss' }));
    expect(JSON.parse(localStorage.getItem('mymlflow.tracking.columns.project:p1')!)).toContain('metrics.val loss');
    await userEvent.click(screen.getByRole('button', { name: 'val loss' }));
    await waitFor(() => expect(lastBody().order_by).toEqual(['metrics.`val loss` ASC']));
  });

  it('restores the saved columns of the experiment', async () => {
    localStorage.setItem('mymlflow.tracking.columns.project:p1', JSON.stringify(['attributes.status', 'metrics.loss']));
    renderPage();
    expect(await screen.findByRole('button', { name: 'loss' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Duration' })).not.toBeInTheDocument();
  });

  it('scopes the search to the picked experiment', async () => {
    renderPage();
    await screen.findByText('baseline');
    await screen.findByRole('option', { name: 'tuning (3)' });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Experiment/ }), 'e1');
    await waitFor(() => expect(lastBody().experiment_ids).toEqual(['e1']));
    expect(lastBody()).not.toHaveProperty('project_id');
  });

  it('groups by a param with counts and the mean of the metric, and collapses a group', async () => {
    localStorage.setItem('mymlflow.tracking.columns.project:p1', JSON.stringify(['attributes.status', 'metrics.loss']));
    renderPage();
    await screen.findByText('baseline');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Group by/ }), 'params.optimizer');
    const adam = screen.getByRole('button', { name: /adam/ });
    expect(adam).toHaveTextContent('2 runs');
    expect(adam).toHaveTextContent('mean loss: 0.2');
    // The run row (sgd-run) is a button too: the group header is the one that expands.
    expect(screen.getAllByRole('button', { name: /sgd/ }).find((b) => b.hasAttribute('aria-expanded'))).toHaveTextContent('1 run');
    await userEvent.click(adam);
    expect(screen.queryByText('baseline')).not.toBeInTheDocument();
    expect(screen.getByText('sgd-run')).toBeInTheDocument();
  });

  it('loads the next page with the page token', async () => {
    search.mockResolvedValueOnce({ runs: [R1], next_page_token: 'tok1', total: 2 });
    search.mockResolvedValueOnce({ runs: [R2], next_page_token: null, total: 2 });
    renderPage();
    await screen.findByText('baseline');
    await userEvent.click(screen.getByRole('button', { name: 'Load more' }));
    expect(await screen.findByText('wider')).toBeInTheDocument();
    expect(lastBody().page_token).toBe('tok1');
    expect(screen.getByText('baseline')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument();
  });

  it('builds the compare link from the selection (2 to 20 runs)', async () => {
    renderPage();
    await screen.findByText('baseline');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select baseline' }));
    expect(screen.getByRole('button', { name: 'Compare (1)' })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select wider' }));
    expect(screen.getByRole('link', { name: 'Compare (2)' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/tracking/compare?runs=r1,r2',
    );
  });

  it('expands a parent run and loads its nested runs by search on the parent', async () => {
    renderPage();
    await screen.findByText('baseline');
    await userEvent.click(screen.getByRole('button', { name: 'Show nested runs of baseline' }));
    expect(await screen.findByText('fold-1')).toBeInTheDocument();
    expect(children).toHaveBeenCalledWith('r1', expect.objectContaining({ project_id: 'p1', view: 'active' }));
    await userEvent.click(screen.getByRole('button', { name: 'Hide nested runs of baseline' }));
    expect(screen.queryByText('fold-1')).not.toBeInTheDocument();
  });

  it('hides the expander of runs that report no nested runs', async () => {
    search.mockResolvedValue(page([{ ...R1, children: 0 }, { ...R2, children: 2 }]));
    renderPage();
    await screen.findByText('baseline');
    expect(screen.queryByRole('button', { name: 'Show nested runs of baseline' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Show nested runs of wider' })).toBeInTheDocument();
  });

  it('filters to the nested runs of a parent from the URL', async () => {
    renderPage('/workspaces/w1/projects/p1/tracking?parent=abcdef1234');
    await screen.findByText('baseline');
    expect(lastBody().filter).toBe("attributes.parent_run_id = 'abcdef1234'");
    expect(screen.getByText('Nested runs of abcdef12')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show all runs again' }));
    await waitFor(() => expect(lastBody()).not.toHaveProperty('filter'));
  });

  it('deletes the selected runs after confirming', async () => {
    renderPage();
    await screen.findByText('baseline');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select baseline' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select sgd-run' }));
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = await screen.findByRole('dialog');
    expect(deleteRun).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteRun).toHaveBeenCalledTimes(2));
    expect(deleteRun.mock.calls.map((c) => c[0]).sort()).toEqual(['r1', 'r3']);
  });

  it('switches to the deleted view and restores a run', async () => {
    renderPage('/workspaces/w1/projects/p1/tracking?view=deleted');
    await screen.findByText('baseline');
    expect(lastBody().view).toBe('deleted');
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select wider' }));
    await userEvent.click(screen.getByRole('button', { name: 'Restore' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(restoreRun).toHaveBeenCalledWith('r2'));
  });

  it('flips between active and deleted with the view buttons', async () => {
    renderPage();
    await screen.findByText('baseline');
    await userEvent.click(screen.getByRole('button', { name: 'Deleted' }));
    await waitFor(() => expect(lastBody().view).toBe('deleted'));
  });

  it('does not offer delete to viewers', async () => {
    access.mockResolvedValue({ can_edit: false, can_manage: false });
    renderPage();
    await screen.findByText('baseline');
    await waitFor(() => expect(access).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
  });

  it('shows the empty state of a project without runs', async () => {
    search.mockResolvedValue(page([]));
    renderPage();
    expect(await screen.findByText('No runs yet')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Failed' }));
    expect(await screen.findByText('No run matches')).toBeInTheDocument();
  });
});
