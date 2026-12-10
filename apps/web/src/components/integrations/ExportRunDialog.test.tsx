import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ExportRunDialog } from './ExportRunDialog';

const m = vi.hoisted(() => ({ exportRun: vi.fn(), conns: vi.fn() }));
vi.mock('@/api/integrations', () => ({ integrationsApi: { exportRun: m.exportRun } }));
vi.mock('@/api/endpoints', () => ({ connectionsApi: { list: m.conns } }));

function renderDialog() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ExportRunDialog workspaceId="ws-1" runId="r1" open onClose={vi.fn()} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.conns.mockResolvedValue([
    { id: 'w1', name: 'wb', kind: 'wandb' },
    { id: 'c1', name: 'comet', kind: 'comet' },
    { id: 'p1', name: 'pg', kind: 'postgres' },
  ]);
  m.exportRun.mockResolvedValue({ target: 'wandb', url: 'https://wandb.ai/a/b/runs/x', points: 12 });
});

describe('ExportRunDialog', () => {
  it('offers only tracker connections and sends the run', async () => {
    const user = userEvent.setup();
    renderDialog();
    const sel = await screen.findByRole('combobox', { name: /Tracker connection/ });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(3));
    expect(screen.queryByRole('option', { name: /pg/ })).not.toBeInTheDocument();
    const send = screen.getByRole('button', { name: 'Export' });
    expect(send).toBeDisabled();
    await user.selectOptions(sel, 'w1');
    await user.type(screen.getByLabelText('Project name'), 'churn');
    await user.type(screen.getByLabelText('Entity or workspace (optional)'), 'acme');
    await user.click(send);
    await waitFor(() =>
      expect(m.exportRun).toHaveBeenCalledWith('ws-1', 'r1', { connection_id: 'w1', project: 'churn', entity: 'acme' }),
    );
    expect(await screen.findByRole('link', { name: 'Exported (12 metric points).' })).toHaveAttribute(
      'href',
      'https://wandb.ai/a/b/runs/x',
    );
  });

  it('shows a failed export', async () => {
    m.exportRun.mockRejectedValue(new Error('the tracker did not accept the run'));
    const user = userEvent.setup();
    renderDialog();
    const sel = await screen.findByRole('combobox', { name: /Tracker connection/ });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(3));
    await user.selectOptions(sel, 'c1');
    await user.type(screen.getByLabelText('Project name'), 'p');
    await user.click(screen.getByRole('button', { name: 'Export' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/did not accept/);
  });
});
