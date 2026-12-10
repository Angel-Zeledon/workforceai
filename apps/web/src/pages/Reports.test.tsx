import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Reports } from './Reports';

const m = vi.hoisted(() => ({
  listReports: vi.fn(),
  createReport: vi.fn(),
  deleteReport: vi.fn(),
  listImports: vi.fn(),
  projects: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/trackingReports', async (orig) => ({
  ...(await orig<typeof import('@/api/trackingReports')>()),
  trackingReportsApi: {
    listReports: (...a: unknown[]) => m.listReports(...a),
    createReport: (...a: unknown[]) => m.createReport(...a),
    deleteReport: (...a: unknown[]) => m.deleteReport(...a),
    listImports: (...a: unknown[]) => m.listImports(...a),
  },
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  projectsApi: { list: (...a: unknown[]) => m.projects(...a) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite, isAdmin: false }),
}));

const REPORT = {
  id: 'rep-1',
  workspace_id: 'w1',
  project_id: null,
  title: 'Weekly tuning',
  current_version: 3,
  created_by: 'u1',
  updated_by: 'u1',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/reports']}>
        <Routes>
          <Route path="/workspaces/:wsId/reports" element={<Reports />} />
          <Route path="/workspaces/:wsId/reports/:reportId" element={<p>editor of the new report</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Reports list', () => {
  beforeEach(() => {
    m.canWrite = true;
    m.listReports.mockReset().mockResolvedValue([REPORT]);
    m.createReport.mockReset().mockResolvedValue({ ...REPORT, id: 'rep-2', content: { blocks: [] } });
    m.deleteReport.mockReset().mockResolvedValue(undefined);
    m.listImports.mockReset().mockResolvedValue([]);
    m.projects.mockReset().mockResolvedValue([{ id: 'p1', name: 'Churn' }]);
  });

  it('lists the reports with their version and links to the editor', async () => {
    renderPage();
    const link = await screen.findByRole('link', { name: 'Weekly tuning' });
    expect(link).toHaveAttribute('href', '/workspaces/w1/reports/rep-1');
    expect(m.listReports).toHaveBeenCalledWith('w1');
    expect(screen.getByRole('row', { name: /Weekly tuning/ })).toHaveTextContent('3');
  });

  it('explains an empty workspace and offers to create the first report', async () => {
    m.listReports.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText('No reports yet')).toBeInTheDocument();
  });

  it('creates a report and opens it', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New report' }));
    const dialog = await screen.findByRole('dialog');
    const create = within(dialog).getByRole('button', { name: 'Create' });
    expect(create).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText('Title'), 'Q4 review');
    await userEvent.click(create);
    await waitFor(() => expect(m.createReport).toHaveBeenCalledWith('w1', { title: 'Q4 review', project_id: null }));
    expect(await screen.findByText('editor of the new report')).toBeInTheDocument();
  });

  it('asks before deleting and then deletes', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Weekly tuning' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('"Weekly tuning" and all its versions will be deleted');
    expect(m.deleteReport).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.deleteReport).toHaveBeenCalledWith('rep-1'));
  });

  it('opens the import dialog from the header', async () => {
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Import runs' }));
    expect(await screen.findByRole('tab', { name: 'From a tracking server' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'From W&B export files' })).toBeInTheDocument();
  });

  it('shows a viewer the reports but no way to change anything', async () => {
    m.canWrite = false;
    renderPage();
    await screen.findByRole('link', { name: 'Weekly tuning' });
    expect(screen.queryByRole('button', { name: 'New report' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Import runs' })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Delete/ })).toBeNull();
  });
});
