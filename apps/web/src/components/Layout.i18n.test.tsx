import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import type { ReactNode } from 'react';
import { Layout } from '@/components/Layout';
import { useAuthStore } from '@/state/auth';
import { useUIPrefs } from '@/state/uiPrefs';
import { LANGUAGE_STORAGE_KEY, i18n } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    workspacesApi: { ...actual.workspacesApi, list: vi.fn().mockResolvedValue([]) },
    authApi: { ...actual.authApi, me: vi.fn().mockResolvedValue(null) },
  };
});
// Rendered by the shell but owned by phase-B page groups.
vi.mock('@/components/CommandPalette', () => ({ CommandPalette: () => null }));
vi.mock('@/components/AIAdvisorWidget', () => ({ AIAdvisorWidget: () => null }));

const USER = { id: 'u1', email: 'ann@example.com', display_name: 'Ann Lee', is_superuser: true };

function Providers({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(['workspaces'], [{ id: 'w1', name: 'Acme Lab' }]);
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/home']}>
        <Routes>
          <Route element={children}>
            <Route path="*" element={null} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  localStorage.clear();
  useUIPrefs.setState({ sidebarCollapsed: false });
  useAuthStore.setState({ accessToken: null, refreshToken: null, user: USER as never });
});

describe('<Layout> i18n', () => {
  it('renders no raw literals: sidebar, user menu, workspace switcher, drawer', () => {
    renderPseudo(<Layout />, { wrapper: Providers });
    fireEvent.click(screen.getByRole('button', { name: pseudo('Account menu') }));
    fireEvent.click(screen.getByRole('button', { name: 'Acme Lab' }));
    fireEvent.click(screen.getByRole('button', { name: pseudo('Open navigation') }));
    expectNoRawLiterals(document.body, { allow: [USER.email, USER.display_name, 'A', 'Acme Lab', '⌘K'] });
  });

  it('switches the shell to Spanish and remembers the choice', () => {
    render(<Layout />, { wrapper: Providers });
    fireEvent.click(screen.getByRole('button', { name: 'Account menu' }));
    fireEvent.click(screen.getByRole('radio', { name: 'Español' }));

    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe('es');
    expect(document.documentElement.lang).toBe('es');
    const nav = within(screen.getByRole('navigation', { name: 'Principal' }));
    expect(nav.getByRole('link', { name: 'Conjuntos de datos' })).toBeInTheDocument();
    expect(nav.getByRole('link', { name: 'Registro de modelos' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cerrar sesión' })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: 'Español' })).toHaveAttribute('aria-checked', 'true');

    act(() => {
      void i18n.changeLanguage('en');
    });
    expect(nav.getByRole('link', { name: 'Datasets' })).toBeInTheDocument();
  });
});
