import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { apiError } from '@/components/agentrt/shipFixtures';

const pub = vi.hoisted(() => ({ info: vi.fn(), chat: vi.fn() }));
vi.mock('@/api/agentrt', async (orig) => ({ ...(await orig<typeof import('@/api/agentrt')>()), publicAgentApi: pub }));

import { PublicAgentChat } from './PublicAgentChat';
import { sessionFor } from '@/components/agentrt/shipHelpers';

const TOKEN = 'age_00000000-0000-0000-0000-000000000000.abcdefghijklmnop';

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/a/${TOKEN}`]}>
        <Routes>
          <Route path="/a/:token" element={<PublicAgentChat />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  pub.info.mockResolvedValue({ alias: 'support', name: 'Support bot', description: 'Answers order questions' });
});

describe('PublicAgentChat', () => {
  it('sends a message with a stable session and shows the answer', async () => {
    pub.chat
      .mockResolvedValueOnce({ status: 'succeeded', content: 'Your order shipped yesterday.', run_id: 'r1' })
      .mockResolvedValueOnce({ status: 'waiting_approval', content: 'x', run_id: 'r2' });
    const user = userEvent.setup();
    setup();
    expect(await screen.findByRole('heading', { name: 'Support bot' })).toBeInTheDocument();
    expect(screen.getByText('Answers order questions')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Message'), 'Where is order 7?');
    await user.click(screen.getByRole('button', { name: 'Send' }));
    expect(await screen.findByText('Your order shipped yesterday.')).toBeInTheDocument();
    expect(screen.getByText('Where is order 7?')).toBeInTheDocument();
    const session = pub.chat.mock.calls[0]![1].session as string;
    expect(pub.chat).toHaveBeenCalledWith(TOKEN, { message: 'Where is order 7?', session });
    expect(session).toMatch(/^[A-Za-z0-9_-]{8,64}$/);

    await user.type(screen.getByLabelText('Message'), 'Cancel it{Enter}');
    expect(await screen.findByText(/needs a person's approval/)).toBeInTheDocument();
    await waitFor(() => expect(pub.chat).toHaveBeenLastCalledWith(TOKEN, { message: 'Cancel it', session }));
    expect(sessionFor(TOKEN)).toBe(session);
  });

  it('says when the link is no longer valid', async () => {
    pub.info.mockRejectedValue(apiError(404, 'agent_publication_not_found'));
    setup();
    expect(await screen.findByText(/This chat link is not valid any more/)).toBeInTheDocument();
  });
});
