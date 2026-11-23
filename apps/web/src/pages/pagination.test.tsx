import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';

// Mutable fake backend: lists can shrink while the user sits on page 2.
const store = vi.hoisted(() => ({
  secrets: [] as Array<Record<string, unknown>>,
  webhooks: [] as Array<Record<string, unknown>>,
}));

vi.mock('@/api/client', () => ({
  api: {
    get: (url: string) => {
      if (url.includes('/secrets')) return Promise.resolve({ data: [...store.secrets] });
      if (url.includes('/webhooks')) return Promise.resolve({ data: { items: [...store.webhooks] } });
      return Promise.resolve({ data: [] });
    },
    post: () => Promise.resolve({ data: {} }),
    delete: () => Promise.resolve({ data: undefined }),
  },
  errorMessage: (e: unknown) => String(e),
}));

vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'owner', isLoading: false, isAdmin: true, canWrite: true }),
}));

import { Secrets } from './Secrets';
import { Webhooks } from './Webhooks';

const pad = (i: number) => String(i).padStart(2, '0');

function renderAt(el: ReactElement, path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/*" element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.restoreAllMocks());

describe('pagination clamps when a list shrinks on the last page', () => {
  it('Secrets: 25 rows paginate at 20, and shrinking to 19 returns to page 1', async () => {
    store.secrets = Array.from({ length: 25 }, (_, i) => ({
      id: `s${pad(i)}`,
      name: `secret-${pad(i)}`,
      kind: 'api_key',
      last4: 'abcd',
      created_at: '2026-01-01T00:00:00Z',
    }));
    const user = userEvent.setup();
    renderAt(<Secrets />, '/workspaces/ws-1/secrets');
    expect(await screen.findByText('secret-00')).toBeInTheDocument();
    expect(screen.queryByText('secret-20')).not.toBeInTheDocument();
    expect(screen.getByText('1-20 of 25')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /next page/i }));
    expect(await screen.findByText('secret-20')).toBeInTheDocument();
    expect(screen.getByText('21-25 of 25')).toBeInTheDocument();

    store.secrets = store.secrets.slice(0, 19);
    await user.click(screen.getAllByRole('button', { name: /delete/i })[0]!);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /delete/i }));
    await waitFor(() => expect(screen.getByText('secret-00')).toBeInTheDocument());
    expect(screen.queryByRole('navigation', { name: /pagination/i })).not.toBeInTheDocument();
  });

  it('Webhooks: shrinking from page 2 clamps to the last remaining page', async () => {
    store.webhooks = Array.from({ length: 45 }, (_, i) => ({
      id: `w${pad(i)}`,
      url: `https://hook.test/${pad(i)}`,
      event_types: [],
      has_secret: true,
      last_fired_at: null,
      last_status_code: null,
      enabled: true,
    }));
    const user = userEvent.setup();
    renderAt(<Webhooks />, '/workspaces/ws-1/webhooks');
    expect(await screen.findByText('https://hook.test/00')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /next page/i }));
    await user.click(screen.getByRole('button', { name: /next page/i }));
    expect(await screen.findByText('41-45 of 45')).toBeInTheDocument();

    store.webhooks = store.webhooks.slice(0, 30);
    await user.click(screen.getAllByRole('button', { name: /delete/i })[0]!);
    await user.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /delete/i }));
    await waitFor(() => expect(screen.getByText('21-30 of 30')).toBeInTheDocument());
    expect(screen.getByText('https://hook.test/29')).toBeInTheDocument();
  });
});
