import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ReportEditor } from './ReportEditor';

const m = vi.hoisted(() => ({
  getReport: vi.fn(),
  saveReport: vi.fn(),
  reportVersions: vi.fn(),
  reportVersion: vi.fn(),
  downloadReport: vi.fn(),
  compare: vi.fn(),
  searchRuns: vi.fn(),
  projects: vi.fn(),
  canWrite: true,
}));
vi.mock('@/api/trackingReports', async (orig) => ({
  ...(await orig<typeof import('@/api/trackingReports')>()),
  trackingReportsApi: {
    getReport: (...a: unknown[]) => m.getReport(...a),
    saveReport: (...a: unknown[]) => m.saveReport(...a),
    reportVersions: (...a: unknown[]) => m.reportVersions(...a),
    reportVersion: (...a: unknown[]) => m.reportVersion(...a),
    downloadReport: (...a: unknown[]) => m.downloadReport(...a),
    compare: (...a: unknown[]) => m.compare(...a),
    searchRuns: (...a: unknown[]) => m.searchRuns(...a),
  },
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  projectsApi: { list: (...a: unknown[]) => m.projects(...a) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite, isAdmin: false }),
}));

const pts = (a: number, b: number) => [
  { step: 0, value: a, timestamp: 1000 },
  { step: 1, value: b, timestamp: 2000 },
];
const COMPARE = {
  runs: [
    { id: 'r1', name: 'baseline', status: 'succeeded' },
    { id: 'r2', name: 'wider', status: 'succeeded' },
  ],
  params: [{ key: 'lr', values: ['0.1', '0.2'], differs: true }],
  metrics: [{ key: 'acc', values: [0.8, 0.9] }],
  series: { acc: [pts(0.6, 0.8), pts(0.7, 0.9)] },
};
const CHART = { type: 'chart', run_ids: ['r1', 'r2'], metric: 'acc', x: 'step', smoothing: 0, log_y: false } as const;
const REPORT = {
  id: 'rep-1',
  workspace_id: 'w1',
  project_id: 'p1',
  title: 'Weekly tuning',
  current_version: 2,
  created_by: 'u1',
  updated_by: 'u1',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-02T10:00:00Z',
  content: { blocks: [{ type: 'markdown', text: 'Hello team' }, CHART] },
};

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/reports/rep-1']}>
        <Routes>
          <Route path="/workspaces/:wsId/reports/:reportId" element={<ReportEditor />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const sectionNames = () => screen.getAllByRole('region').map((r) => r.getAttribute('aria-label'));

describe('ReportEditor', () => {
  beforeEach(() => {
    m.canWrite = true;
    m.getReport.mockReset().mockResolvedValue(REPORT);
    m.saveReport.mockReset().mockImplementation(async (_id: string, body: { title: string; content: unknown }) => ({
      ...REPORT,
      title: body.title,
      content: body.content,
      current_version: 3,
    }));
    m.reportVersions.mockReset().mockResolvedValue([
      { version: 1, title: 'Old title', note: 'first draft', created_by: 'u1', created_at: '2026-12-01T10:00:00Z' },
      { version: 2, title: 'Weekly tuning', note: null, created_by: 'u1', created_at: '2026-12-02T10:00:00Z' },
    ]);
    m.reportVersion.mockReset().mockResolvedValue({
      version: 1,
      title: 'Old title',
      note: 'first draft',
      created_by: 'u1',
      created_at: '2026-12-01T10:00:00Z',
      content: { blocks: [{ type: 'markdown', text: 'Draft text' }] },
    });
    m.downloadReport.mockReset().mockResolvedValue(undefined);
    m.compare.mockReset().mockResolvedValue(COMPARE);
    m.searchRuns.mockReset().mockResolvedValue({
      runs: [{ id: 'r1', name: 'baseline', started_at: null }],
      next_page_token: null,
      total: 1,
    });
    m.projects.mockReset().mockResolvedValue([{ id: 'p1', name: 'Churn' }]);
  });

  it('draws every block live from the current data of its runs', async () => {
    renderPage();
    expect((await screen.findAllByText('Hello team')).length).toBeGreaterThan(0);
    await waitFor(() => expect(m.compare).toHaveBeenCalledWith(['r1', 'r2']));
    expect(await screen.findByRole('img', { name: /acc over steps/ })).toBeInTheDocument();
  });

  it('adds blocks of every kind, in order', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    for (const name of ['Text', 'Table', 'Params that differ', 'Scatter', 'Parallel coordinates', 'Metric chart'])
      await userEvent.click(screen.getByRole('button', { name }));
    expect(sectionNames()).toEqual([
      'Block 1: Text',
      'Block 2: Metric chart',
      'Block 3: Text',
      'Block 4: Table',
      'Block 5: Params that differ',
      'Block 6: Scatter',
      'Block 7: Parallel coordinates',
      'Block 8: Metric chart',
    ]);
  });

  it('moves and removes blocks', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    const first = screen.getByRole('region', { name: 'Block 1: Text' });
    await userEvent.click(within(first).getByRole('button', { name: 'Move down' }));
    expect(sectionNames()).toEqual(['Block 1: Metric chart', 'Block 2: Text']);
    await userEvent.click(within(screen.getByRole('region', { name: 'Block 1: Metric chart' })).getByRole('button', { name: 'Remove block' }));
    expect(sectionNames()).toEqual(['Block 1: Text']);
  });

  it('keeps Save off until something changed, then saves the content and the note as a new version', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    const text = within(screen.getByRole('region', { name: 'Block 1: Text' })).getByLabelText(/^Text/);
    await userEvent.clear(text);
    await userEvent.type(text, 'New words');
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByLabelText('Note (optional)'), 'reworded intro');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(m.saveReport).toHaveBeenCalledTimes(1));
    expect(m.saveReport).toHaveBeenCalledWith('rep-1', {
      title: 'Weekly tuning',
      content: { blocks: [{ type: 'markdown', text: 'New words' }, CHART] },
      note: 'reworded intro',
    });
    expect(await screen.findByText('Saved as version 3.')).toBeInTheDocument();
    expect(screen.queryByText('Unsaved changes')).toBeNull();
  });

  it('omits the note when none is written', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    await userEvent.type(screen.getByLabelText('Title'), '!');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(m.saveReport).toHaveBeenCalled());
    expect(m.saveReport.mock.calls[0]![1]).not.toHaveProperty('note');
    expect(m.saveReport.mock.calls[0]![1].title).toBe('Weekly tuning!');
  });

  it('chooses runs for a new chart block and fills in the first metric', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    m.compare.mockResolvedValue({
      runs: [{ id: 'r1', name: 'baseline', status: 'succeeded' }],
      params: [],
      metrics: [{ key: 'acc', values: [0.8] }],
      series: { acc: [pts(0.6, 0.8)] },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Metric chart' }));
    const block = screen.getByRole('region', { name: 'Block 3: Metric chart' });
    expect(within(block).getByText('Choose the runs this block shows.')).toBeInTheDocument();
    await userEvent.click(within(block).getByRole('button', { name: 'Choose runs' }));
    const picker = await screen.findByRole('dialog');
    await userEvent.click(await within(picker).findByRole('checkbox', { name: /baseline/ }));
    expect(m.searchRuns).toHaveBeenCalledWith(expect.objectContaining({ project_id: 'p1' }));
    await userEvent.click(within(picker).getByRole('button', { name: 'Use these runs' }));
    await waitFor(() => expect(m.compare).toHaveBeenCalledWith(['r1']));
    await waitFor(() => expect(within(block).getByLabelText('Metric')).toHaveValue('acc'));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Save version' }));
    await waitFor(() => expect(m.saveReport).toHaveBeenCalled());
    expect(m.saveReport.mock.calls[0]![1].content.blocks[2]).toEqual({
      type: 'chart',
      run_ids: ['r1'],
      metric: 'acc',
      x: 'step',
      smoothing: 0,
      log_y: false,
    });
  });

  it('opens an older version read only and restores it as a new version', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    await userEvent.click(screen.getByRole('button', { name: 'Versions' }));
    const list = await screen.findByRole('dialog');
    expect(await within(list).findByText('first draft')).toBeInTheDocument();
    await userEvent.click(within(list).getByRole('button', { name: 'View version 1' }));
    expect(m.reportVersion).toHaveBeenCalledWith('rep-1', 1);
    expect(await screen.findByText(/You are viewing version 1/)).toBeInTheDocument();
    expect(screen.getByText('Draft text')).toBeInTheDocument();
    // read only: no editing controls
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove block' })).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Restore this version' }));
    await waitFor(() => expect(m.saveReport).toHaveBeenCalled());
    expect(m.saveReport).toHaveBeenCalledWith('rep-1', {
      title: 'Old title',
      content: { blocks: [{ type: 'markdown', text: 'Draft text' }] },
      note: 'Restored from version 1',
    });
    await waitFor(() => expect(screen.queryByText(/You are viewing version/)).toBeNull());
  });

  it('can go back to the current version without saving', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    await userEvent.click(screen.getByRole('button', { name: 'Versions' }));
    await userEvent.click(await screen.findByRole('button', { name: 'View version 1' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Back to current' }));
    expect((await screen.findAllByText('Hello team')).length).toBeGreaterThan(0);
    expect(m.saveReport).not.toHaveBeenCalled();
  });

  it('exports the saved version as HTML or PDF', async () => {
    renderPage();
    await screen.findAllByText('Hello team'); // the editor box and the live preview
    await userEvent.click(screen.getByRole('button', { name: 'Export PDF' }));
    await waitFor(() => expect(m.downloadReport).toHaveBeenCalledWith('rep-1', 'pdf', 'weekly-tuning', undefined));
    await userEvent.click(screen.getByRole('button', { name: 'Export HTML' }));
    await waitFor(() => expect(m.downloadReport).toHaveBeenCalledWith('rep-1', 'html', 'weekly-tuning', undefined));
  });

  it('lets a viewer read and export but not edit', async () => {
    m.canWrite = false;
    renderPage();
    expect((await screen.findAllByText('Hello team')).length).toBeGreaterThan(0);
    expect(screen.getByText('Read only')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Text' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove block' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Move down' })).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.getByRole('button', { name: 'Export HTML' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Versions' })).toBeEnabled();
  });
});
