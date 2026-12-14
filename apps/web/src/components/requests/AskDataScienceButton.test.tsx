import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AskDataScienceButton } from './AskDataScienceButton';

const m = vi.hoisted(() => ({ create: vi.fn(), canWrite: { value: true } }));

vi.mock('@/api/requests', async (orig) => {
  const real = await orig<typeof import('@/api/requests')>();
  return {
    ...real,
    requestsApi: { create: m.create, triageUsers: vi.fn().mockResolvedValue([{ id: 'u1', name: 'Dani', email: 'd@x', role: 'data_scientist' }]) },
  };
});
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: false, role: 'analyst', isLoading: false }),
}));

function renderButton() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AskDataScienceButton wsId="ws-1" context={{ kind: 'query', id: 'q1', name: 'Renewals by month' }} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
});

describe('AskDataScienceButton', () => {
  it('opens the form with the page context and sends it with the request', async () => {
    m.create.mockResolvedValue({ id: 'r1', number: 3 });
    renderButton();
    await userEvent.click(screen.getByRole('button', { name: 'Ask data science' }));
    expect(await screen.findByText(/Saved query - Renewals by month/)).toBeInTheDocument();
    expect(screen.getByLabelText('Title')).toHaveValue('About Renewals by month');
    await userEvent.type(screen.getByLabelText('Question'), 'Why?');
    await userEvent.click(screen.getByRole('button', { name: 'Send request' }));
    await waitFor(() => expect(m.create).toHaveBeenCalled());
    expect(m.create.mock.calls[0]![1]).toMatchObject({
      context_kind: 'query',
      context_id: 'q1',
      context_name: 'Renewals by month',
    });
    expect(await screen.findByText('Request #3 sent. You can follow it in Requests.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open request' })).toHaveAttribute('href', '/workspaces/ws-1/requests?request=r1');
  });

  it('is not offered to read-only roles', () => {
    m.canWrite.value = false;
    renderButton();
    expect(screen.queryByRole('button', { name: 'Ask data science' })).toBeNull();
  });

  it('shows the coded error and keeps the form', async () => {
    m.create.mockRejectedValue(new Error('boom'));
    renderButton();
    await userEvent.click(screen.getByRole('button', { name: 'Ask data science' }));
    await userEvent.type(await screen.findByLabelText('Question'), 'Why?');
    await userEvent.click(screen.getByRole('button', { name: 'Send request' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect((screen.getByLabelText('Question') as HTMLTextAreaElement).value).toContain('Why?');
  });
});
