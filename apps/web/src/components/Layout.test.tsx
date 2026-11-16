import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Layout } from './Layout';
import { useAuthStore } from '@/state/auth';
import { useUIPrefs } from '@/state/uiPrefs';
import { APP_NAME } from '@/config';

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    workspacesApi: { ...actual.workspacesApi, list: vi.fn().mockResolvedValue([]) },
    authApi: { ...actual.authApi, me: vi.fn().mockResolvedValue(null) },
    runsApi: { ...actual.runsApi, get: vi.fn().mockResolvedValue(null) },
    deploymentsApi: { ...actual.deploymentsApi, get: vi.fn().mockResolvedValue(null) },
    llmApi: {
      ...actual.llmApi,
      getSettings: vi.fn().mockResolvedValue(null),
      listConsultations: vi.fn().mockResolvedValue([]),
    },
  };
});

function setup(path: string, superuser = false) {
  localStorage.clear();
  useUIPrefs.setState({ sidebarCollapsed: null });
  useAuthStore.setState({
    accessToken: null,
    refreshToken: null,
    user: {
      id: 'u1',
      email: 'a@b.co',
      display_name: 'Ann',
      is_superuser: superuser,
    } as never,
  });
  // Seed + never-stale so no query fires (and none resolves outside act()).
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  qc.setQueryData(['workspaces'], []);
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter
        initialEntries={[path]}
        future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
      >
        <Routes>
          <Route element={<Layout />}>
            <Route path="*" element={<div>PAGE</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const rail = () => within(screen.getByRole('navigation', { name: 'Main' }));

describe('<Layout>', () => {
  beforeEach(() => {
    localStorage.clear();
    useUIPrefs.setState({ sidebarCollapsed: null });
  });

  it('without a workspace shows only workspaces + API keys', () => {
    setup('/');
    expect(rail().getByRole('link', { name: 'Workspaces' })).toBeInTheDocument();
    expect(rail().getByRole('link', { name: 'API keys' })).toBeInTheDocument();
    expect(rail().queryByRole('link', { name: 'Datasets' })).toBeNull();
    expect(rail().queryByRole('link', { name: 'Audit log' })).toBeNull();
  });

  it('with a workspace shows workspace destinations with labels and active state', () => {
    setup('/workspaces/w1/datasets');
    for (const name of ['Dashboard', 'Projects', 'Datasets', 'Deployments', 'Settings']) {
      expect(rail().getByRole('link', { name })).toBeInTheDocument();
    }
    expect(rail().getByRole('link', { name: 'Datasets' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(rail().getByRole('link', { name: 'Projects' })).not.toHaveAttribute(
      'aria-current',
    );
  });

  it('shows visible text labels under grouped section headers when expanded', () => {
    setup('/workspaces/w1/datasets');
    for (const group of ['Build', 'Models', 'Automation', 'Workspace']) {
      expect(rail().getByRole('button', { name: group })).toHaveAttribute(
        'aria-expanded',
        'true',
      );
    }
    expect(rail().queryByRole('button', { name: 'Admin' })).toBeNull();
    expect(rail().getByText('Model registry')).toBeVisible();
    expect(screen.getAllByText(APP_NAME).length).toBeGreaterThan(0);
    expect(rail().getByRole('link', { name: 'Integrations' })).toHaveAttribute(
      'href',
      '/workspaces/w1/admin/integrations',
    );
  });

  it('groups collapse and remember their state', () => {
    const { unmount } = setup('/workspaces/w1/datasets');
    fireEvent.click(rail().getByRole('button', { name: 'Models' }));
    expect(rail().queryByRole('link', { name: 'Deployments' })).toBeNull();
    expect(rail().getByRole('button', { name: 'Models' })).toHaveAttribute(
      'aria-expanded',
      'false',
    );
    expect(JSON.parse(localStorage.getItem('pycaret-nav-closed-groups')!)).toEqual([
      'models',
    ]);
    unmount();
    // Re-render without clearing storage.
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    qc.setQueryData(['workspaces'], []);
    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter
          initialEntries={['/workspaces/w1/datasets']}
          future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
        >
          <Routes>
            <Route element={<Layout />}>
              <Route path="*" element={<div>PAGE</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(rail().queryByRole('link', { name: 'Deployments' })).toBeNull();
    expect(rail().getByRole('link', { name: 'Datasets' })).toBeInTheDocument();
  });

  it('collapse toggle shrinks to an icon rail with tooltips and persists', () => {
    setup('/workspaces/w1/datasets');
    fireEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }));
    expect(useUIPrefs.getState().sidebarCollapsed).toBe(true);
    expect(rail().queryByText('Model registry')).toBeNull();
    expect(rail().getByRole('link', { name: 'Model registry' })).toHaveAttribute(
      'title',
      'Model registry',
    );
    fireEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(useUIPrefs.getState().sidebarCollapsed).toBe(false);
    expect(rail().getByText('Model registry')).toBeVisible();
  });

  it('Settings is active on /admin subpages but not double-highlighted with Integrations', () => {
    setup('/workspaces/w1/admin/integrations');
    expect(rail().getByRole('link', { name: 'Integrations' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(rail().getByRole('link', { name: 'Settings' })).not.toHaveAttribute('aria-current');
  });

  it('Settings is active on its own page', () => {
    setup('/workspaces/w1/admin');
    expect(rail().getByRole('link', { name: 'Settings' })).toHaveAttribute('aria-current', 'page');
    expect(rail().getByRole('link', { name: 'Integrations' })).not.toHaveAttribute('aria-current');
  });

  describe('width-based default', () => {
    const original = window.matchMedia;
    const mockWidth = (wide: boolean) => {
      window.matchMedia = ((q: string) => ({
        matches: wide,
        media: q,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
      })) as unknown as typeof window.matchMedia;
    };
    afterEach(() => {
      window.matchMedia = original;
    });

    it('collapses below 1280px when there is no saved choice', () => {
      mockWidth(false);
      setup('/workspaces/w1');
      expect(rail().queryByText('Model registry')).toBeNull();
      expect(screen.getByRole('button', { name: 'Expand sidebar' })).toBeInTheDocument();
    });

    it('expands at 1280px and above', () => {
      mockWidth(true);
      setup('/workspaces/w1');
      expect(rail().getByText('Model registry')).toBeVisible();
    });

    it('an explicit choice beats the width default', () => {
      mockWidth(false);
      setup('/workspaces/w1');
      useUIPrefs.setState({ sidebarCollapsed: false });
      return screen.findByText('Model registry');
    });
  });

  it('superusers see platform admin destinations', () => {
    setup('/', true);
    expect(rail().getByRole('button', { name: 'Admin' })).toBeInTheDocument();
    for (const name of ['Platform users', 'Audit log', 'Queues & workers']) {
      expect(rail().getByRole('link', { name })).toBeInTheDocument();
    }
  });

  it('user menu: theme options are named, legal links present, Escape closes', () => {
    setup('/');
    const btn = screen.getByRole('button', { name: 'Account menu' });
    fireEvent.click(btn);
    for (const name of ['Light', 'Dark', 'System']) {
      expect(screen.getByRole('radio', { name })).toBeInTheDocument();
    }
    expect(screen.getByRole('link', { name: 'Terms' })).toHaveAttribute(
      'href',
      '/legal/terms',
    );
    expect(screen.getByRole('link', { name: 'Privacy' })).toHaveAttribute(
      'href',
      '/legal/privacy',
    );
    expect(screen.getByRole('link', { name: 'Cookies' })).toHaveAttribute(
      'href',
      '/legal/cookies',
    );
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('link', { name: 'Terms' })).toBeNull();
    expect(btn).toHaveFocus();
  });

  it('mobile drawer lists labelled destinations and closes on Escape and backdrop', () => {
    setup('/workspaces/w1');
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    const drawer = within(screen.getByRole('dialog', { name: 'Navigation' }));
    expect(drawer.getByText('Datasets')).toBeInTheDocument();
    expect(drawer.getByText('API keys')).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByTestId('mobile-drawer')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    fireEvent.click(screen.getByTestId('drawer-backdrop'));
    expect(screen.queryByTestId('mobile-drawer')).toBeNull();
  });

  it('outside click closes the user menu without moving focus to the trigger', () => {
    setup('/');
    const btn = screen.getByRole('button', { name: 'Account menu' });
    fireEvent.click(btn);
    return new Promise<void>((resolve) => {
      setTimeout(() => {
        fireEvent.click(document.body);
        expect(screen.queryByRole('link', { name: 'Terms' })).toBeNull();
        expect(btn).not.toHaveFocus();
        resolve();
      }, 10);
    });
  });

  it('mobile drawer locks body scroll and restores it on close', () => {
    setup('/workspaces/w1');
    document.body.style.overflow = 'auto';
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    expect(document.body.style.overflow).toBe('hidden');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(document.body.style.overflow).toBe('auto');
    document.body.style.overflow = '';
  });

  it('mobile drawer closes after navigating', () => {
    setup('/workspaces/w1');
    fireEvent.click(screen.getByRole('button', { name: 'Open navigation' }));
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Navigation' })).getByText('Datasets'),
    );
    expect(screen.queryByTestId('mobile-drawer')).toBeNull();
  });
});
