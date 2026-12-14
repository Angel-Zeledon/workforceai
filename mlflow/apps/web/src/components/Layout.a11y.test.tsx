import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { Layout } from './Layout';
import { useAuthStore } from '@/state/auth';
import { useUIPrefs } from '@/state/uiPrefs';

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    workspacesApi: { ...actual.workspacesApi, list: vi.fn().mockResolvedValue([]) },
    authApi: { ...actual.authApi, me: vi.fn().mockResolvedValue(null) },
    runsApi: { ...actual.runsApi, get: vi.fn().mockResolvedValue(null) },
    deploymentsApi: { ...actual.deploymentsApi, get: vi.fn().mockResolvedValue(null) },
  };
});
vi.mock('@/components/AIAdvisorWidget', () => ({ AIAdvisorWidget: () => null }));

function Page() {
  return <h1>Heading for {useLocation().pathname}</h1>;
}

function setup(path: string) {
  localStorage.clear();
  useUIPrefs.setState({ sidebarCollapsed: false });
  useAuthStore.setState({
    accessToken: null,
    refreshToken: null,
    user: { id: 'u1', email: 'a@b.co', display_name: 'Ann', is_superuser: false } as never,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(
    ['workspaces'],
    [
      { id: 'w1', name: 'Alpha' },
      { id: 'w2', name: 'Beta' },
    ],
  );
  qc.setQueryData(['workspaces', 'w1'], { id: 'w1', name: 'Alpha' });
  qc.setQueryData(['projects', 'w1'], []);
  qc.setQueryData(['me', 'ui-state'], {});
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="*" element={<Page />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('<Layout> accessibility', () => {
  it('has a skip link as the first focus stop that moves focus to <main>', async () => {
    const user = userEvent.setup();
    setup('/workspaces/w1');
    await user.tab();
    const skip = screen.getByRole('link', { name: 'Skip to content' });
    expect(skip).toHaveFocus();
    expect(skip).toHaveAttribute('href', '#main-content');
    await user.keyboard('{Enter}');
    expect(screen.getByRole('main')).toHaveFocus();
    expect(screen.getByRole('main')).toHaveAttribute('id', 'main-content');
  });

  it('moves focus to the new page heading after navigating', async () => {
    const user = userEvent.setup();
    setup('/workspaces/w1');
    const nav = within(screen.getByRole('navigation', { name: 'Main' }));
    await user.click(nav.getByRole('link', { name: 'Datasets' }));
    const heading = await screen.findByRole('heading', { level: 1, name: /datasets/ });
    await waitFor(() => expect(heading).toHaveFocus());
  });

  it('project-level items are plain links that never open the switcher popover', async () => {
    const user = userEvent.setup();
    setup('/workspaces/w1');
    const nav = within(screen.getByRole('navigation', { name: 'Main' }));
    for (const [name, href] of [
      ['Project overview', '/workspaces/w1/projects'],
      ['Recipes', '/workspaces/w1/pipelines'],
      ['Runs', '/workspaces/w1/runs'],
    ] as const) {
      const link = nav.getByRole('link', { name });
      expect(link).not.toHaveAttribute('aria-haspopup');
      expect(link).toHaveAttribute('href', href);
    }
    await user.click(nav.getByRole('link', { name: 'Runs' }));
    await screen.findByRole('heading', { level: 1, name: /workspaces\/w1\/runs/ });
    // The context switcher popover stays closed (group headings are aria-expanded too, so check popups only).
    expect(document.querySelector('[aria-haspopup][aria-expanded="true"]')).toBeNull();
  });

  it('context switcher exposes its popup state, marks the current workspace and restores focus on Escape', async () => {
    const user = userEvent.setup();
    setup('/workspaces/w1');
    const sidebar = within(screen.getByRole('complementary', { name: 'Sidebar' }));
    const trigger = sidebar.getByRole('button', { name: /^Workspace Alpha/ });
    expect(trigger).toHaveAttribute('aria-haspopup', 'true');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    await user.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    const menu = document.getElementById(trigger.getAttribute('aria-controls') ?? '');
    expect(menu).not.toBeNull();
    const items = within(menu!);
    expect(items.getByRole('link', { name: 'Alpha' })).toHaveAttribute('aria-current', 'true');
    expect(items.getByRole('link', { name: 'Beta' })).not.toHaveAttribute('aria-current');
    items.getByRole('link', { name: 'Beta' }).focus();
    await user.keyboard('{Escape}');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(trigger).toHaveFocus();
  });

  it('marks exactly one sidebar item as the current page', () => {
    setup('/workspaces/w1/datasets');
    const nav = within(screen.getByRole('navigation', { name: 'Main' }));
    const current = nav.getAllByRole('link').filter((a) => a.getAttribute('aria-current') === 'page');
    expect(current.map((a) => a.textContent)).toEqual(['Datasets']);
  });

  it('lists the feature store in the Data group; on its page only that entry is current', () => {
    setup('/workspaces/w1/feature-store');
    const nav = within(screen.getByRole('navigation', { name: 'Main' }));
    const entry = within(nav.getByRole('list', { name: 'Data' })).getByRole('link', { name: 'Feature store' });
    expect(entry).toHaveAttribute('href', '/workspaces/w1/feature-store');
    const current = nav.getAllByRole('link').filter((a) => a.getAttribute('aria-current') === 'page');
    expect(current.map((a) => a.textContent)).toEqual(['Feature store']);
  });
});
