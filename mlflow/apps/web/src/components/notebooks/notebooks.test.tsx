import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { VersionsDrawer } from './VersionsDrawer';
import { RunJobDialog, coerce } from './RunJobDialog';
import { NotebookActions } from './NotebookActions';
import { LiteLimitsBanner } from './LiteLimitsBanner';

const m = vi.hoisted(() => ({
  versions: vi.fn(), restore: vi.fn(), diff: vi.fn(), parameters: vi.fn(), submitRun: vi.fn(),
  runs: vi.fn(), cancelRun: vi.fn(), runOutput: vi.fn(), gitPush: vi.fn(), gitPull: vi.fn(),
  pipelineStep: vi.fn(), liteKey: vi.fn(),
}));
vi.mock('@/api/notebookServers', () => ({
  notebookMgmtApi: m,
  notebookServersApi: { liteKey: m.liteKey },
}));

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const V = (n: number, source = 'save') => ({
  notebook_id: 'n1', version: n, sha256: 'x', size_bytes: 1, source, message: null, created_by: null, created_at: null,
});

beforeEach(() => {
  Object.values(m).forEach((f) => f.mockReset());
  m.versions.mockResolvedValue([V(3), V(2), V(1, 'git')]);
  m.runs.mockResolvedValue([]);
});

describe('VersionsDrawer', () => {
  it('lists versions, shows a diff and restores', async () => {
    m.diff.mockResolvedValue({ from: 2, to: 3, changes: [{ op: 'changed', index: 0, cell_type: 'code', diff: '-a\n+b' }] });
    m.restore.mockResolvedValue({ restored_from: 2, version: 4 });
    const onRestored = vi.fn();
    wrap(<VersionsDrawer notebookId="n1" open canEdit onClose={() => {}} onRestored={onRestored} />);
    expect(await screen.findByText('Version 3')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Compare with latest Version 2/ }));
    expect(await screen.findByText(/-a/)).toBeInTheDocument();
    expect(m.diff).toHaveBeenCalledWith('n1', 2, 3);
    await userEvent.click(screen.getByRole('button', { name: /Restore Version 2/ }));
    await waitFor(() => expect(m.restore).toHaveBeenCalledWith('n1', 2));
    expect(await screen.findByText('Restored version 2 as version 4.')).toBeInTheDocument();
    expect(onRestored).toHaveBeenCalled();
  });

  it('hides restore for read-only users', async () => {
    wrap(<VersionsDrawer notebookId="n1" open canEdit={false} onClose={() => {}} />);
    await screen.findByText('Version 3');
    expect(screen.queryByRole('button', { name: /Restore/ })).toBeNull();
  });
});

describe('RunJobDialog', () => {
  it('builds the parameter form and submits typed values', async () => {
    m.parameters.mockResolvedValue({
      notebook_id: 'n1',
      parameters: {
        alpha: { type: 'number', default: 0.5 },
        rounds: { type: 'integer', default: 3 },
        fast: { type: 'boolean', default: false },
        name: { type: 'string', default: 'a' },
      },
    });
    m.submitRun.mockResolvedValue({ id: 'r1' });
    wrap(<RunJobDialog notebookId="n1" open canEdit onClose={() => {}} />);
    const alpha = await screen.findByLabelText(/alpha/);
    await userEvent.clear(alpha);
    await userEvent.type(alpha, '0.25');
    await userEvent.selectOptions(screen.getByLabelText(/fast/), 'true');
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    await waitFor(() => expect(m.submitRun).toHaveBeenCalled());
    expect(m.submitRun.mock.calls[0]).toEqual([
      'n1',
      { parameters: { alpha: 0.25, rounds: 3, fast: true, name: 'a' } },
    ]);
  });

  it('rejects an invalid number without calling the API', async () => {
    m.parameters.mockResolvedValue({ notebook_id: 'n1', parameters: { rounds: { type: 'integer', default: 3 } } });
    wrap(<RunJobDialog notebookId="n1" open canEdit onClose={() => {}} />);
    const f = await screen.findByLabelText(/rounds/);
    await userEvent.clear(f);
    await userEvent.type(f, 'abc');
    await userEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(await screen.findByText('The value of rounds is not valid.')).toBeInTheDocument();
    expect(m.submitRun).not.toHaveBeenCalled();
  });

  it('shows runs with download and cancel', async () => {
    m.parameters.mockResolvedValue({ notebook_id: 'n1', parameters: {} });
    m.runs.mockResolvedValue([
      { id: 'r-running', status: 'running', has_output: false, error: null, created_at: null },
      { id: 'r-done', status: 'succeeded', has_output: true, error: null, created_at: null },
    ]);
    m.cancelRun.mockResolvedValue({});
    wrap(<RunJobDialog notebookId="n1" open canEdit onClose={() => {}} />);
    expect(await screen.findByText('This notebook has no parameters cell.')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Download output' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(m.cancelRun).toHaveBeenCalledWith('r-running'));
  });

  it('coerces by type', () => {
    expect(coerce({ type: 'array', default: [] }, '[1,2]')).toEqual([1, 2]);
    expect(coerce({ type: 'boolean', default: false }, 'true')).toBe(true);
  });
});

describe('NotebookActions', () => {
  it('pushes, pulls and copies the pipeline step', async () => {
    m.gitPush.mockResolvedValue({ path: 'nb/a.ipynb' });
    m.gitPull.mockResolvedValue({ path: 'nb/a.ipynb', changed: false });
    m.pipelineStep.mockResolvedValue({ kind: 'notebook', name: 'a' });
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    wrap(<NotebookActions notebookId="n1" canEdit />);
    await userEvent.click(screen.getByRole('button', { name: 'Git push' }));
    expect(await screen.findByText('Pushed to nb/a.ipynb.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Git pull' }));
    expect(await screen.findByText('Already up to date.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Copy pipeline step' }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(JSON.parse(writeText.mock.calls[0][0])).toMatchObject({ kind: 'notebook' });
  });
});

describe('LiteLimitsBanner', () => {
  it('lists the limits and shows the key once with the connect snippet', async () => {
    m.liteKey.mockResolvedValue({ key: 'sk-short', expires_at: '2026-12-10T10:00:00Z', scopes: ['read'] });
    wrap(<LiteLimitsBanner workspaceId="w1" sampleMb={20} />);
    expect(screen.getByText('Browser notebooks: limits')).toBeInTheDocument();
    expect(screen.getByText('Data samples are capped at 20 MB.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Create a read key' }));
    const snippet = await screen.findByTestId('lite-snippet');
    expect(within(snippet).getByText(/mlflow_es_lite/)).toBeInTheDocument();
    expect(snippet.textContent).toContain('sk-short');
    expect(snippet.textContent?.trim().split('\n')).toHaveLength(3);
    expect(screen.queryByRole('button', { name: 'Create a read key' })).toBeNull();
  });
});
