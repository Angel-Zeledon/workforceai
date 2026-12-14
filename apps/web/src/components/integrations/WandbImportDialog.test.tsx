import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { WandbImportDialog } from './WandbImportDialog';

const m = vi.hoisted(() => ({
  projectsList: vi.fn(),
  importRuns: vi.fn(),
  conns: vi.fn(),
  ours: vi.fn(),
}));

vi.mock('@/api/integrations', () => ({
  integrationsApi: { wandbProjects: m.projectsList, wandbImport: m.importRuns },
}));
vi.mock('@/api/endpoints', () => ({
  connectionsApi: { list: m.conns },
  projectsApi: { list: m.ours },
}));

function renderDialog(onImported = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <WandbImportDialog workspaceId="ws-1" open onClose={vi.fn()} onImported={onImported} />
    </QueryClientProvider>,
  );
  return onImported;
}

beforeEach(() => {
  vi.clearAllMocks();
  m.conns.mockResolvedValue([
    { id: 'w1', name: 'wb', kind: 'wandb' },
    { id: 'p1', name: 'pg', kind: 'postgres' },
  ]);
  m.ours.mockResolvedValue([{ id: 'proj1', name: 'Churn' }]);
  m.projectsList.mockResolvedValue({ projects: [{ entity: 'acme', name: 'vision' }] });
  m.importRuns.mockResolvedValue({ source: 'wandb', imported: 4, skipped: 1, failed: 0, truncated: true, runs: [] });
});

describe('WandbImportDialog', () => {
  it('lists only W&B connections and keeps Import disabled until everything is picked', async () => {
    renderDialog();
    const sel = await screen.findByRole('combobox', { name: 'W&B connection' });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(2));
    expect(screen.queryByRole('option', { name: 'pg' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Import runs' })).toBeDisabled();
  });

  it('lists projects, imports and reports counts', async () => {
    const user = userEvent.setup();
    const onImported = renderDialog();
    const sel = await screen.findByRole('combobox', { name: 'W&B connection' });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(2));
    await user.selectOptions(sel, 'w1');
    await user.click(screen.getByRole('button', { name: 'List projects' }));
    await waitFor(() => expect(m.projectsList).toHaveBeenCalledWith('ws-1', 'w1', undefined));
    expect(await screen.findByRole('combobox', { name: 'W&B project' })).toHaveValue('vision');
    expect(screen.getByLabelText('Entity (user or team)')).toHaveValue('acme');
    const target = screen.getByRole('combobox', { name: 'Receiving project' });
    await waitFor(() => expect(target.querySelectorAll('option')).toHaveLength(2));
    await user.selectOptions(target, 'proj1');
    await user.click(screen.getByRole('button', { name: 'Import runs' }));
    await waitFor(() =>
      expect(m.importRuns).toHaveBeenCalledWith('ws-1', {
        connection_id: 'w1',
        entity: 'acme',
        project: 'vision',
        project_id: 'proj1',
        limit: 50,
      }),
    );
    expect(await screen.findByRole('status')).toHaveTextContent('Imported 4 runs, skipped 1, failed 0.');
    expect(screen.getByText(/More runs exist/)).toBeInTheDocument();
    expect(onImported).toHaveBeenCalled();
  });

  it('shows the failure of the project listing', async () => {
    m.projectsList.mockRejectedValue(new Error('invalid API key'));
    const user = userEvent.setup();
    renderDialog();
    const sel = await screen.findByRole('combobox', { name: 'W&B connection' });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(2));
    await user.selectOptions(sel, 'w1');
    await user.click(screen.getByRole('button', { name: 'List projects' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid API key/i);
  });
});
