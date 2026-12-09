import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { PublicStatus } from '@/api/types';
import { StatusPage } from './StatusPage';

const get = vi.fn();
vi.mock('@/api/endpoints', () => ({ statusApi: { get: () => get() } }));

const day = (d: string, uptime: number | null, state: 'up' | 'degraded' | 'down' | null = 'up') => ({
  day: d,
  uptime,
  state,
});
const doc: PublicStatus = {
  state: 'down',
  updated_at: '2026-12-07T10:00:00Z',
  components: [
    {
      id: 'api',
      state: 'operational',
      latency_ms: 12,
      uptime_90d: 100,
      days: [day('2026-12-06', 100), day('2026-12-07', 100)],
    },
    {
      id: 'predictions',
      state: 'degraded',
      latency_ms: 2500,
      uptime_90d: 97.5,
      days: [day('2026-12-06', 95, 'degraded'), day('2026-12-07', null, null)],
    },
    {
      id: 'email',
      state: 'down',
      latency_ms: null,
      uptime_90d: 80,
      days: [day('2026-12-06', 80, 'down'), day('2026-12-07', null, null)],
    },
  ],
  incidents: [
    {
      id: 'i1',
      title: { en: 'Slow predictions', es: 'Predicciones lentas' },
      impact: 'major',
      status: 'monitoring',
      components: ['predictions'],
      created_at: '2026-12-07T08:00:00Z',
      resolved_at: null,
      updates: [
        {
          status: 'investigating',
          message: { en: 'We are looking into it.', es: 'Lo estamos investigando.' },
          at: '2026-12-07T08:00:00Z',
        },
        {
          status: 'monitoring',
          message: { en: 'A fix is in place.', es: 'Hay un arreglo aplicado.' },
          at: '2026-12-07T09:00:00Z',
        },
      ],
    },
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
  it('shows the overall state, latency and the 90 day uptime of each component', async () => {
    get.mockResolvedValue(doc);
    mount();
    expect(await screen.findByText('Some systems are down')).toBeInTheDocument();
    expect(screen.getByText('Predictions')).toBeInTheDocument();
    expect(screen.getByText('Email')).toBeInTheDocument();
    expect(screen.getByText('Down')).toBeInTheDocument();
    expect(screen.getByText('97.5% over 90 days')).toBeInTheDocument();
    expect(screen.getByText('2500 ms')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Incident feed (Atom)' })).toHaveAttribute(
      'href',
      '/api/v1/public/status/feed.xml?lang=en',
    );
    expect(screen.getByRole('link', { name: 'JSON' })).toHaveAttribute('href', '/api/v1/public/status');
  });

  it('lists recent incidents with their timeline', async () => {
    get.mockResolvedValue(doc);
    mount();
    expect(await screen.findByText('Slow predictions')).toBeInTheDocument();
    expect(screen.getByText('We are looking into it.')).toBeInTheDocument();
    expect(screen.getByText('A fix is in place.')).toBeInTheDocument();
  });

  it('says so when there are no incidents', async () => {
    get.mockResolvedValue({ ...doc, state: 'operational', incidents: [] });
    mount();
    expect(await screen.findByText('No incidents in the last 30 days.')).toBeInTheDocument();
  });

  it('says so when the status cannot be loaded', async () => {
    get.mockRejectedValue(new Error('down'));
    mount();
    expect(await screen.findByRole('alert', {}, { timeout: 5000 })).toHaveTextContent(
      /could not load the status/,
    );
  });
});
