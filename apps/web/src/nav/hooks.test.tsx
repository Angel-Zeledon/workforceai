import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';
import { Tabs } from '@/components/ui/Tabs';
import { Breadcrumbs } from '@/nav/Breadcrumbs';
import { landingPath, useTrackLastProject } from '@/nav/lastProject';
import { useNavContext } from '@/nav/useNavContext';
import { useUrlTab } from '@/nav/useUrlTab';
import { useAuthStore } from '@/state/auth';

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: vi.fn(async (id: string) => ({ id, name: 'Studio demo' })) },
  projectsApi: { get: vi.fn(async (ws: string, id: string) => ({ id, workspace_id: ws, name: 'Juice demo' })) },
  runsApi: {
    get: vi.fn(async (id: string) => ({ id, workspace_id: 'w1', project_id: 'p1', experiment_id: 'e1' })),
  },
  trialsApi: { get: vi.fn(async (id: string) => ({ id, run_id: 'a1b2c3d4', workspace_id: 'w1', name: null, model_id: 'catboost' })) },
  deploymentsApi: { get: vi.fn() },
  registryApi: { get: vi.fn() },
  pipelineSpecsApi: { get: vi.fn() },
  dataSourcesApi: { get: vi.fn() },
  experimentsApi: { get: vi.fn() },
}));

function wrap(ui: ReactNode, path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function Probe() {
  const nav = useNavContext();
  return (
    <p data-testid="probe">
      {nav.level}|{nav.section}|{nav.wsId}|{nav.projectId}|{nav.entities.project?.name ?? '-'}
    </p>
  );
}

describe('useNavContext + <Breadcrumbs>', () => {
  it('resolves a flat run URL to its project and builds the full trail', async () => {
    wrap(
      <>
        <Probe />
        <Breadcrumbs />
      </>,
      '/runs/a1b2c3d4/trials/t1',
    );
    await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('project|runs|w1|p1|Juice demo'));
    const nav = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(nav).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Studio demo',
      'Juice demo',
      'Runs',
      'Run #a1b2c3',
      'catboost',
    ]);
    expect(within(nav).getByRole('link', { name: 'Run #a1b2c3' })).toHaveAttribute('href', '/runs/a1b2c3d4');
    expect(within(nav).getByText('catboost')).toHaveAttribute('aria-current', 'page');
  });

  it('renders nothing on public pages', () => {
    wrap(<Breadcrumbs />, '/login');
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument();
  });
});

describe('useTrackLastProject', () => {
  beforeEach(() => {
    localStorage.clear();
    useAuthStore.setState({ user: { id: 'u1' } as never });
  });

  function Tracker() {
    useTrackLastProject();
    return null;
  }

  it('remembers a project once it has loaded', async () => {
    wrap(<Tracker />, '/workspaces/w1/projects/p1/pipeline-studio');
    await waitFor(() => expect(landingPath('u1')).toBe('/workspaces/w1/projects/p1'));
  });

  it('remembers a workspace visit', async () => {
    wrap(<Tracker />, '/workspaces/w2');
    await waitFor(() => expect(landingPath('u1')).toBe('/workspaces/w2'));
  });
});

describe('useUrlTab', () => {
  function Page() {
    const tab = useUrlTab({
      tabs: [
        { value: 'leaderboard', label: 'Leaderboard' },
        { value: 'compare', label: 'Compare' },
        { value: 'log', label: 'Log' },
      ],
      'aria-label': 'Run views',
    });
    const { search } = useLocation();
    return (
      <>
        <Tabs {...tab.tabsProps} />
        <div {...tab.panelProps}>panel {tab.value}</div>
        <p data-testid="search">{search}</p>
        <p data-testid="href">{tab.hrefFor('log')}</p>
      </>
    );
  }

  it('syncs the active tab with ?tab= and links the panel', async () => {
    const user = userEvent.setup();
    wrap(<Page />, '/runs/r1?tab=compare&x=1');
    expect(screen.getByRole('tab', { name: 'Compare' })).toHaveAttribute('aria-selected', 'true');
    const panel = screen.getByRole('tabpanel');
    expect(panel).toHaveTextContent('panel compare');
    expect(panel).toHaveAccessibleName('Compare');
    expect(screen.getByRole('tab', { name: 'Compare' })).toHaveAttribute('aria-controls', panel.id);
    expect(screen.getByTestId('href')).toHaveTextContent('?tab=log&x=1');

    await user.click(screen.getByRole('tab', { name: 'Log' }));
    expect(screen.getByTestId('search')).toHaveTextContent('?tab=log&x=1');
    await act(async () => {
      await user.click(screen.getByRole('tab', { name: 'Leaderboard' }));
    });
    // The default tab keeps the URL clean.
    expect(screen.getByTestId('search')).toHaveTextContent('?x=1');
  });

  it('falls back to the default tab for unknown values', () => {
    wrap(<Page />, '/runs/r1?tab=bogus');
    expect(screen.getByRole('tab', { name: 'Leaderboard' })).toHaveAttribute('aria-selected', 'true');
  });
});
