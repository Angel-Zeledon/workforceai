import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { setLanguage } from '@/i18n';

const m = vi.hoisted(() => ({ deployments: vi.fn(), reports: vi.fn() }));

vi.mock('@/api/endpoints', () => ({
  deploymentsApi: { list: m.deployments },
  driftApi: { list: m.reports },
}));
vi.mock('@/components/monitoring/DriftAlertsPanel', () => ({ DriftAlertList: () => null }));

import { DriftBody } from '@/components/monitoring/DriftBody';

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/drift']}>
        <Routes>
          <Route path="/workspaces/:wsId/drift" element={children} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  m.deployments.mockResolvedValue([
    { id: 'dep-1', endpoint_slug: 'churn-prod' },
    { id: 'dep-2', endpoint_slug: 'fraud-eu' },
  ]);
  m.reports.mockResolvedValue([]);
});
afterEach(async () => {
  vi.clearAllMocks();
  await act(() => setLanguage('en'));
});

describe('DriftBody', () => {
  it('lists reports per deployment id, never with the workspace id', async () => {
    render(<DriftBody wsId="ws-1" />, { wrapper });
    await screen.findByText(/No drift reports yet/);
    expect(m.deployments).toHaveBeenCalledWith('ws-1');
    expect(m.reports.mock.calls.map((c) => c[0]).sort()).toEqual(['dep-1', 'dep-2']);
  });

  it('shows the empty state without any request when the workspace has no deployments', async () => {
    m.deployments.mockResolvedValue([]);
    render(<DriftBody wsId="ws-1" />, { wrapper });
    await screen.findByText(/No drift reports yet/);
    expect(m.reports).not.toHaveBeenCalled();
  });

  it('shows a translated error, not the raw server text', async () => {
    await act(() => setLanguage('es'));
    m.reports.mockRejectedValue(new Error('deployment not found'));
    render(<DriftBody wsId="ws-1" />, { wrapper });
    expect(await screen.findByText(/No se pudieron cargar los informes de deriva/)).toBeInTheDocument();
    expect(screen.queryByText(/deployment not found/)).not.toBeInTheDocument();
  });
});
