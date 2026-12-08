import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { PublicStatus } from '@/api/types';
import { StatusPage } from './StatusPage';

const get = vi.fn();
vi.mock('@/api/endpoints', () => ({ statusApi: { get: () => get() } }));

const day = (d: string, uptime: number | null) => ({ day: d, uptime });
const doc: PublicStatus = {
  state: 'degraded',
  updated_at: '2026-12-07T10:00:00Z',
  components: [
    { id: 'api', state: 'operational', uptime_90d: 100, days: [day('2026-12-06', 100), day('2026-12-07', 100)] },
    { id: 'predictions', state: 'degraded', uptime_90d: 97.5, days: [day('2026-12-06', 95), day('2026-12-07', null)] },
  ],
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <StatusPage />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe('StatusPage', () => {
  it('shows the overall state and the 90 day uptime of each component', async () => {
    get.mockResolvedValue(doc);
    mount();
    expect(await screen.findByText('Some systems are degraded')).toBeInTheDocument();
    expect(screen.getByText('Predictions')).toBeInTheDocument();
    expect(screen.getByText('97.5% over 90 days')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Incident feed (Atom)' })).toHaveAttribute(
      'href',
      '/api/v1/public/status/feed.xml',
    );
  });

  it('says so when the status cannot be loaded', async () => {
    get.mockRejectedValue(new Error('down'));
    mount();
    expect(await screen.findByRole("alert", {}, { timeout: 5000 })).toHaveTextContent(/could not load the status/);
  });
});
