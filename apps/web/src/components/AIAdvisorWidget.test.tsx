import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AIAdvisorWidget } from './AIAdvisorWidget';
import { useAuthStore } from '@/state/auth';

const getSettings = vi.fn();
const listConsultations = vi.fn();
const listMembers = vi.fn();

vi.mock('@/api/endpoints', () => ({
  llmApi: {
    getSettings: (ws: string) => getSettings(ws),
    listConsultations: (ws: string, n: number) => listConsultations(ws, n),
  },
  membersApi: { list: (ws: string) => listMembers(ws) },
}));

function renderWidget() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1']}>
        <AIAdvisorWidget />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('<AIAdvisorWidget>', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    listConsultations.mockResolvedValue([]);
    useAuthStore.setState({
      user: { id: 'me', email: 'me@x.io', display_name: 'Me', is_superuser: false },
    } as never);
  });

  it('is icon-only on desktop (the word appears on hover) and keeps its accessible name', () => {
    renderWidget();
    const button = screen.getByRole('button', { name: 'Toggle AI Advisor' });
    expect(button).toHaveClass('group');
    expect(button.querySelector('span')).toHaveClass('md:max-w-0', 'md:group-hover:max-w-[4rem]');
  });

  it('a failed settings query is an error with Retry, not "connect a provider" (X-7)', async () => {
    listMembers.mockResolvedValue([{ user_id: 'me', role: 'admin' }]);
    getSettings.mockRejectedValueOnce(new Error('down')).mockResolvedValueOnce(null);
    const user = userEvent.setup();
    renderWidget();
    await user.click(screen.getByRole('button', { name: 'Toggle AI Advisor' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Couldn't check the AI provider/);
    expect(screen.queryByText('Connect a provider')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Connect a provider')).toBeInTheDocument();
  });

  it('viewers do not get a Connect button into the admin-only form (X-7)', async () => {
    listMembers.mockResolvedValue([{ user_id: 'me', role: 'viewer' }]);
    getSettings.mockResolvedValue(null);
    const user = userEvent.setup();
    renderWidget();
    await user.click(screen.getByRole('button', { name: 'Toggle AI Advisor' }));
    expect(await screen.findByText(/Ask a workspace admin to connect a provider/)).toBeInTheDocument();
    expect(screen.queryByText('Connect a provider')).not.toBeInTheDocument();
  });

  it('closes on Escape and returns focus to the toggle (X-7)', async () => {
    listMembers.mockResolvedValue([{ user_id: 'me', role: 'admin' }]);
    getSettings.mockResolvedValue(null);
    const user = userEvent.setup();
    renderWidget();
    const toggle = screen.getByRole('button', { name: 'Toggle AI Advisor' });
    await user.click(toggle);
    const panel = await screen.findByRole('complementary', { name: 'AI Advisor panel' });
    expect(panel).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument();
    expect(toggle).toHaveFocus();
  });
});
