import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Dashboards } from './Dashboards';

const listDashboards = vi.fn();
const createDashboard = vi.fn();
const deleteDashboard = vi.fn();
const canWrite = vi.fn();
vi.mock('@/api/trackingBoards', () => ({
  trackingBoardsApi: {
    listDashboards: (...a: unknown[]) => listDashboards(...a),
    createDashboard: (...a: unknown[]) => createDashboard(...a),
    deleteDashboard: (...a: unknown[]) => deleteDashboard(...a),
    listRules: () => Promise.resolve([]),
    listEvents: () => Promise.resolve([]),
  },
}));
vi.mock('@/api/endpoints', () => ({ projectsApi: { list: () => Promise.resolve([{ id: 'p1', name: 'Churn' }]) } }));
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => ({ canWrite: canWrite() }) }));

const row = { id: 'd1', name: 'main', project_id: 'p1', panel_count: 3, updated_at: '2026-12-01T10:00:00Z', description: null };

function renderPage(url = '/workspaces/w1/runs/charts') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/runs/charts" element={<Dashboards />} />
          <Route path="/workspaces/:wsId/runs/charts/:dashId" element={<p>board page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Dashboards', () => {
  beforeEach(() => {
    canWrite.mockReset().mockReturnValue(true);
    listDashboards.mockReset().mockResolvedValue([row]);
    createDashboard.mockReset().mockResolvedValue({ id: 'd2' });
    deleteDashboard.mockReset().mockResolvedValue(undefined);
  });

  it('lists dashboards with their project and panel count', async () => {
    renderPage();
    expect(await screen.findByRole('link', { name: 'main' })).toHaveAttribute('href', '/workspaces/w1/runs/charts/d1');
    expect(await screen.findByText('Churn')).toBeInTheDocument();
    expect(screen.getByText('3')).toBeInTheDocument();
  });

  it('creates a dashboard in a project and opens it', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New run chart' }));
    const dlg = await screen.findByRole('dialog');
    await userEvent.type(within(dlg).getByLabelText('Name'), 'Boards');
    expect(within(dlg).getByRole('button', { name: 'Create' })).toBeDisabled();
    await userEvent.click(within(dlg).getByLabelText('Project'));
    await userEvent.click(await screen.findByRole('option', { name: 'Churn' }));
    await userEvent.click(within(dlg).getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(createDashboard).toHaveBeenCalledWith('w1', { project_id: 'p1', name: 'Boards' }));
    expect(await screen.findByText('board page')).toBeInTheDocument();
  });

  it('deletes after confirming', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete main' }));
    const dlg = await screen.findByRole('dialog');
    await userEvent.click(within(dlg).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteDashboard).toHaveBeenCalled());
    expect(deleteDashboard.mock.calls[0]![0]).toBe('d1');
  });

  it('gives a viewer no create or delete', async () => {
    canWrite.mockReturnValue(false);
    renderPage();
    await screen.findByRole('link', { name: 'main' });
    expect(screen.queryByRole('button', { name: 'New run chart' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Delete main' })).toBeNull();
  });

  it('shows the empty state', async () => {
    listDashboards.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText('No dashboards yet')).toBeInTheDocument();
  });

  it('opens the alerts tab from the URL', async () => {
    renderPage('/workspaces/w1/runs/charts?tab=alerts');
    expect(await screen.findByText('No alerts yet')).toBeInTheDocument();
  });
});
