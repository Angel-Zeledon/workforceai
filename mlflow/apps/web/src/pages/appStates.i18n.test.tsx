import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { NotFound } from '@/pages/NotFound';
import { CrashScreen } from '@/components/AppErrorBoundary';
import { FullPageLoader } from '@/components/FullPageState';
import { BootstrapGate } from '@/components/BootstrapGate';
import { setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const mocks = vi.hoisted(() => ({ status: vi.fn() }));
vi.mock('@/api/endpoints', () => ({ setupApi: { status: mocks.status } }));

function at(path: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
      </QueryClientProvider>
    );
  };
}

describe('app-level states have no raw literals', () => {
  it('404', () => {
    renderPseudo(<NotFound />, { wrapper: at('/nope') });
    expect(screen.getByRole('heading', { name: pseudo('Page not found') })).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('crash screen', () => {
    renderPseudo(<CrashScreen error={new Error('boom')} />, { wrapper: at('/') });
    expect(screen.getByRole('button', { name: pseudo('Reload page') })).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('full-page loader', () => {
    renderPseudo(<FullPageLoader />, { wrapper: at('/') });
    expect(screen.getByRole('status', { name: pseudo('Loading the app') })).toBeInTheDocument();
    expectNoRawLiterals();
  });

  it('server unreachable during the setup check, with a working retry', async () => {
    mocks.status
      .mockRejectedValueOnce(new Error('Network Error'))
      .mockRejectedValueOnce(new Error('Network Error'))
      .mockResolvedValue({ is_bootstrapped: true, user_count: 1, workspace_count: 1 });
    renderPseudo(
      <BootstrapGate>
        <p data-i18n-ignore>APP</p>
      </BootstrapGate>,
      { wrapper: at('/login') },
    );
    expect(
      await screen.findByRole('heading', { name: pseudo("Can't reach the server") }, { timeout: 4000 }),
    ).toBeInTheDocument();
    expectNoRawLiterals();
    fireEvent.click(screen.getByRole('button', { name: pseudo('Retry') }));
    await waitFor(() => expect(screen.getByText('APP')).toBeInTheDocument());
  });
});

describe('Spanish', () => {
  afterEach(async () => {
    await act(() => setLanguage('en'));
  });

  it('the 404 page is translated', async () => {
    await act(() => setLanguage('es'));
    render(<NotFound />, { wrapper: at('/nope') });
    expect(screen.getByRole('heading', { name: 'Página no encontrada' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Ir al inicio' })).toBeInTheDocument();
  });
});
