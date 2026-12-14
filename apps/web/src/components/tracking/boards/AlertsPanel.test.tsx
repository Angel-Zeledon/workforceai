import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AlertsPanel } from './AlertsPanel';

const listRules = vi.fn();
const listEvents = vi.fn();
const patchRule = vi.fn();
const deleteRule = vi.fn();
const createRule = vi.fn();
vi.mock('@/api/trackingBoards', () => ({
  trackingBoardsApi: {
    listRules: (...a: unknown[]) => listRules(...a),
    listEvents: (...a: unknown[]) => listEvents(...a),
    patchRule: (...a: unknown[]) => patchRule(...a),
    deleteRule: (...a: unknown[]) => deleteRule(...a),
    createRule: (...a: unknown[]) => createRule(...a),
  },
}));

const rule = {
  id: 'a1',
  name: 'loss too high',
  metric_key: 'val_loss',
  op: 'gt',
  threshold: 2,
  consecutive: 3,
  channels: [{ kind: 'webhook' }],
  enabled: true,
  last_fired_at: null,
  project_id: null,
  experiment_id: null,
};

function renderPanel(canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AlertsPanel wsId="w1" canWrite={canWrite} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AlertsPanel', () => {
  beforeEach(() => {
    listRules.mockReset().mockResolvedValue([rule]);
    listEvents.mockReset().mockResolvedValue([
      { id: 'e1', rule_name: 'loss too high', run_id: 'run12345678', metric_key: 'val_loss', value: 3.5, step: 4, status: 'open', opened_at: null },
    ]);
    patchRule.mockReset().mockResolvedValue({ ...rule, enabled: false });
    deleteRule.mockReset().mockResolvedValue(undefined);
    createRule.mockReset().mockResolvedValue(rule);
  });

  it('lists the rules with their condition and the recent breaches', async () => {
    renderPanel();
    expect(await screen.findByText('loss too high', { selector: 'td' })).toBeInTheDocument();
    expect(screen.getByText(/val_loss > 2/)).toBeInTheDocument();
    expect(screen.getByText('Open')).toBeInTheDocument();
    expect(screen.getByText(/val_loss = 3.5/)).toBeInTheDocument();
  });

  it('pauses a rule', async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: 'Pause' }));
    await waitFor(() => expect(patchRule).toHaveBeenCalledWith('a1', { enabled: false }));
  });

  it('deletes a rule after confirming', async () => {
    renderPanel();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete loss too high' }));
    const dlg = await screen.findByRole('dialog');
    await userEvent.click(within(dlg).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteRule).toHaveBeenCalled());
    expect(deleteRule.mock.calls[0]![0]).toBe('a1');
  });

  it('hides the write actions from a viewer', async () => {
    renderPanel(false);
    await screen.findByText('loss too high', { selector: 'td' });
    expect(screen.queryByRole('button', { name: 'Pause' })).toBeNull();
  });

  it('shows the empty state when there are no rules', async () => {
    listRules.mockResolvedValue([]);
    renderPanel();
    expect(await screen.findByText('No alerts yet')).toBeInTheDocument();
  });
});
