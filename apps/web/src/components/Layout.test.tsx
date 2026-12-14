import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { Layout } from './Layout';
import { projectsApi } from '@/api/endpoints';
import { useAuthStore } from '@/state/auth';
import { useUIPrefs } from '@/state/uiPrefs';
import { readNavMemory, rememberProject, rememberWorkspace } from '@/nav/lastProject';

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    workspacesApi: {
      ...actual.workspacesApi,
      list: vi.fn().mockResolvedValue([]),
      get: vi.fn().mockResolvedValue(null),
    },
    projectsApi: {
      ...actual.projectsApi,
      list: vi.fn().mockResolvedValue([]),
      get: vi.fn().mockResolvedValue(null),
    },
    authApi: { ...actual.authApi, me: vi.fn().mockResolvedValue(null) },
    runsApi: { ...actual.runsApi, get: vi.fn().mockResolvedValue(null) },
    deploymentsApi: { ...actual.deploymentsApi, get: vi.fn().mockResolvedValue(null) },
  };
});
vi.mock('@/components/AIAdvisorWidget', () => ({ AIAdvisorWidget: () => null }));

const WS = { id: 'w1', name: 'Studio demo' };
const PROJECT = { id: 'p1', name: 'Juice demo', workspace_id: 'w1' };

function Where() {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{`${pathname}${search}`}</div>;
}

interface SetupOptions {
  superuser?: boolean;
  workspaces?: { id: string; name: string }[];
  seed?: (qc: QueryClient) => void;
  keepStorage?: boolean;
}

function setup(path: string, { superuser = false, workspaces = [WS], seed, keepStorage = false }: SetupOptions = {}) {
  if (!keepStorage) localStorage.clear();
  useUIPrefs.setState({ sidebarCollapsed: false });
  useAuthStore.setState({
    accessToken: null,
    refreshToken: null,
    user: { id: 'u1', email: 'a@b.co', display_name: 'Ann', is_superuser: superuser } as never,
  });
  // Seed + never-stale so no query fires (and none resolves outside act()).
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(['workspaces'], workspaces);
  qc.setQueryData(['workspaces', 'w1'], WS);
  qc.setQueryData(['projects', 'w1', 'p1'], PROJECT);
  qc.setQueryData(['projects', 'w1'], [PROJECT, { id: 'p2', name: 'Churn 2026', workspace_id: 'w1' }]);
  seed?.(qc);
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route element={<Layout />}>
            <Route path="*" element={<Where />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const sidebarNav = () => within(screen.getByRole('navigation', { name: 'Main' }));
const sidebar = () => within(screen.getByRole('complementary', { name: 'Sidebar' }));
const tabBar = () => within(screen.getByRole('navigation', { name: 'Main sections' }));
// Every sidebar item (links, or buttons that open the project picker).
const navLinkNames = () => sidebarNav()
    .getAllByRole('listitem')
    .filter((li) => !li.parentElement?.closest('li')) // sub-items (Data > Feature store) are not top-level
    .map((li) => li.querySelector('a,button')?.textContent ?? li.textContent);
// "Start with a question" first since WAVE8-ONBOARD (controller decision); "Reports" last since
// WAVE12-TRACKSRV. INT21b keeps both: 9 items.
const STABLE = ['Start with a question', 'Projects', 'Overview', 'Data', 'Pipelines', 'Runs', 'Saved models', 'Deployments', 'Reports'];

describe('<Layout> sidebar', () => {
  beforeEach(() => localStorage.clear());

  it('project level: the stable items, active from the registry section', () => {
    setup('/workspaces/w1/projects/p1/pipeline-studio');
    expect(navLinkNames()).toEqual(STABLE);
    expect(sidebarNav().getByRole('link', { name: 'Pipelines' })).toHaveAttribute('aria-current', 'page');
    expect(sidebarNav().getByRole('link', { name: 'Overview' })).not.toHaveAttribute('aria-current');
    // Workspace-scoped sections keep the project in the URL.
    expect(sidebarNav().getByRole('link', { name: 'Data' })).toHaveAttribute(
      'href',
      '/workspaces/w1/datasets?project=p1',
    );
    expect(sidebarNav().getByRole('link', { name: 'Runs' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/runs',
    );
  });

  it('workspace level: the same items, Data active', () => {
    setup('/workspaces/w1/datasets');
    expect(navLinkNames()).toEqual(STABLE);
    expect(sidebarNav().getByRole('link', { name: 'Data' })).toHaveAttribute('aria-current', 'page');
    expect(sidebarNav().getByRole('link', { name: 'Data' })).toHaveAttribute('href', '/workspaces/w1/datasets');
  });

  it('flat run URLs resolve to the run project and highlight Runs', () => {
    setup('/runs/r1', {
      seed: (qc) => qc.setQueryData(['runs', 'r1'], { id: 'r1', workspace_id: 'w1', project_id: 'p1' }),
    });
    expect(sidebarNav().getByRole('link', { name: 'Runs' })).toHaveAttribute('aria-current', 'page');
    expect(navLinkNames()).toEqual(STABLE);
  });

  it('workspace level without a project: project-only items are links to workspace-wide pages, never a popover; Projects stays active', () => {
    setup('/workspaces/w1');
    expect(navLinkNames()).toEqual(STABLE);
    expect(sidebarNav().getByRole('link', { name: 'Projects' })).toHaveAttribute('aria-current', 'page');
    expect(sidebarNav().getByRole('link', { name: 'Data' })).toHaveAttribute('href', '/workspaces/w1/datasets');
    expect(sidebarNav().getByRole('link', { name: 'Overview' })).toHaveAttribute('href', '/workspaces/w1');
    expect(sidebarNav().getByRole('link', { name: 'Pipelines' })).toHaveAttribute('href', '/workspaces/w1/pipelines');
    expect(sidebarNav().getByRole('link', { name: 'Runs' })).toHaveAttribute('href', '/workspaces/w1/runs');
    expect(sidebarNav().queryByRole('button', { name: 'Runs' })).toBeNull();
    fireEvent.click(sidebarNav().getByRole('link', { name: 'Runs' }));
    expect(sidebar().queryByRole('group', { name: 'Switch project or workspace' })).toBeNull();
  });

  it('workspace level with a remembered project: items go to that project', () => {
    rememberProject('u1', 'w1', 'p1');
    setup('/workspaces/w1', { keepStorage: true });
    expect(navLinkNames()).toEqual(STABLE);
    expect(sidebarNav().getByRole('link', { name: 'Runs' })).toHaveAttribute('href', '/workspaces/w1/projects/p1/runs');
    expect(sidebarNav().getByRole('link', { name: 'Saved models' })).toHaveAttribute('href', '/workspaces/w1/models?project=p1');
  });

  it('settings pages highlight the footer Settings item', () => {
    setup('/workspaces/w1/settings/members');
    const settings = sidebar().getByRole('link', { name: 'Settings' });
    expect(settings).toHaveAttribute('aria-current', 'page');
    expect(settings).toHaveAttribute('href', '/workspaces/w1/settings');
    expect(sidebarNav().queryByRole('link', { current: 'page' })).toBeNull();
  });

  it('"Start with a question" is the first main item (once) and is in the More sheet', () => {
    setup('/workspaces/w1/start');
    const start = sidebarNav().getByRole('link', { name: 'Start with a question' });
    expect(start).toHaveAttribute('href', '/workspaces/w1/start');
    expect(start).toHaveAttribute('aria-current', 'page');
    expect(sidebarNav().getByRole('link', { name: 'Projects' })).not.toHaveAttribute('aria-current');
    expect(sidebar().getAllByRole('link', { name: 'Start with a question' })).toHaveLength(1);
    fireEvent.click(tabBar().getByRole('button', { name: 'More' }));
    expect(
      within(screen.getByRole('dialog', { name: 'More' })).getByRole('link', { name: 'Start with a question' }),
    ).toHaveAttribute('href', '/workspaces/w1/start');
  });

  it('footer has Settings, Help and the user menu; brand is "mymlflow"', () => {
    setup('/workspaces/w1');
    expect(sidebar().getByRole('link', { name: 'Help' })).toHaveAttribute('href', 'https://mymlflow.com/docs');
    expect(sidebar().getByRole('button', { name: 'Account menu' })).toBeInTheDocument();
    expect(sidebar().getByRole('link', { name: 'mymlflow home' })).toBeInTheDocument();
  });

  it('off-level pages keep the last workspace nav in view', () => {
    rememberWorkspace('u1', 'w1');
    setup('/account', { keepStorage: true });
    expect(navLinkNames()).toEqual(STABLE);
    expect(sidebarNav().queryByRole('link', { current: 'page' })).toBeNull();
  });

  it('without any workspace shows the switcher placeholder and the same items', () => {
    setup('/', { workspaces: [] });
    expect(sidebar().getByRole('button', { name: 'Choose a workspace' })).toBeInTheDocument();
    expect(navLinkNames()).toEqual(STABLE);
    expect(sidebar().queryByRole('link', { name: 'Settings' })).toBeNull();
  });

  it('collapse toggle shrinks to an icon rail with named items and persists', () => {
    setup('/workspaces/w1/datasets');
    fireEvent.click(screen.getByRole('button', { name: 'Collapse sidebar' }));
    expect(useUIPrefs.getState().sidebarCollapsed).toBe(true);
    expect(sidebarNav().queryByText('Data')).toBeNull();
    expect(sidebarNav().getByRole('link', { name: 'Data' })).toHaveAttribute('title', 'Data');
    fireEvent.click(screen.getByRole('button', { name: 'Expand sidebar' }));
    expect(useUIPrefs.getState().sidebarCollapsed).toBe(false);
    expect(sidebarNav().getByText('Data')).toBeVisible();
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
      useUIPrefs.setState({ sidebarCollapsed: null });
      return screen.findByRole('button', { name: 'Expand sidebar' });
    });

    it('expands at 1280px and above', () => {
      mockWidth(true);
      setup('/workspaces/w1');
      useUIPrefs.setState({ sidebarCollapsed: null });
      return screen.findByRole('button', { name: 'Collapse sidebar' });
    });
  });
});

describe('<Layout> top bar', () => {
  it('renders the registry breadcrumb and one up-arrow to the parent', () => {
    setup('/workspaces/w1/projects/p1/pipeline-studio');
    const crumbs = within(screen.getByRole('navigation', { name: 'Breadcrumb' }));
    expect(crumbs.getByRole('link', { name: 'Studio demo' })).toHaveAttribute('href', '/workspaces/w1');
    expect(crumbs.getByRole('link', { name: 'Juice demo' })).toHaveAttribute('href', '/workspaces/w1/projects/p1');
    expect(crumbs.getByText('Pipelines')).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Up to Juice demo' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1',
    );
  });

  it('theme toggle flips between light and dark', () => {
    setup('/workspaces/w1');
    useUIPrefs.setState({ theme: 'light' });
    fireEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }));
    expect(useUIPrefs.getState().theme).toBe('dark');
    fireEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }));
    expect(useUIPrefs.getState().theme).toBe('light');
  });
});

describe('<Layout> context switcher', () => {
  it('names workspace and project, lists projects and workspaces, Escape restores focus', () => {
    setup('/workspaces/w1/projects/p1');
    const trigger = sidebar().getByRole('button', { name: /^Project Juice demo in Studio demo/ });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(within(trigger).getByText('Studio demo')).toBeInTheDocument();
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute('aria-expanded', 'true');
    const menu = within(document.getElementById(trigger.getAttribute('aria-controls')!)!);
    expect(menu.getByText('Projects in Studio demo')).toBeInTheDocument();
    expect(menu.getByRole('link', { name: 'Juice demo' })).toHaveAttribute('aria-current', 'true');
    expect(menu.getByRole('link', { name: 'Churn 2026' })).toHaveAttribute('href', '/workspaces/w1/projects/p2');
    expect(menu.getByRole('link', { name: 'All projects' })).toHaveAttribute('href', '/workspaces/w1');
    expect(menu.getByRole('link', { name: 'New project' })).toBeInTheDocument();
    expect(menu.getByRole('link', { name: 'Studio demo' })).toHaveAttribute('aria-current', 'true');
    expect(menu.getByRole('link', { name: 'All workspaces' })).toHaveAttribute('href', '/');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
    expect(trigger).toHaveFocus();
  });

  it('choosing a project navigates there and closes the popover', () => {
    setup('/workspaces/w1/projects/p1');
    const trigger = sidebar().getByRole('button', { name: /^Project Juice demo/ });
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole('link', { name: 'Churn 2026' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/workspaces/w1/projects/p2');
    expect(trigger).toHaveAttribute('aria-expanded', 'false');
  });
});

describe('<Layout> user menu', () => {
  it('has Account, API keys, theme and legal links; Escape closes and refocuses', () => {
    setup('/workspaces/w1');
    const btn = screen.getByRole('button', { name: 'Account menu' });
    fireEvent.click(btn);
    const menu = within(screen.getByRole('group', { name: 'Account' }));
    expect(menu.getByRole('link', { name: 'Account' })).toHaveAttribute('href', '/account');
    expect(menu.getByRole('link', { name: 'API keys' })).toHaveAttribute('href', '/account?tab=api-keys');
    expect(menu.queryByRole('link', { name: 'Platform admin' })).toBeNull();
    for (const name of ['Light', 'Dark', 'System']) expect(menu.getByRole('radio', { name })).toBeInTheDocument();
    expect(menu.getByRole('link', { name: 'Terms' })).toHaveAttribute('href', '/legal/terms');
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('group', { name: 'Account' })).toBeNull();
    expect(btn).toHaveFocus();
  });

  it('superusers get Platform admin', () => {
    setup('/workspaces/w1', { superuser: true });
    fireEvent.click(screen.getByRole('button', { name: 'Account menu' }));
    expect(
      within(screen.getByRole('group', { name: 'Account' })).getByRole('link', { name: 'Platform admin' }),
    ).toHaveAttribute('href', '/admin/users');
  });

  it('outside click closes the user menu without moving focus to the trigger', async () => {
    setup('/workspaces/w1');
    const btn = screen.getByRole('button', { name: 'Account menu' });
    fireEvent.click(btn);
    await new Promise((r) => setTimeout(r, 10));
    fireEvent.click(document.body);
    expect(screen.queryByRole('group', { name: 'Account' })).toBeNull();
    expect(btn).not.toHaveFocus();
  });
});

describe('<Layout> mobile tab bar', () => {
  it('project level: fixed four tabs + More with the rest, Settings and account links', () => {
    setup('/workspaces/w1/projects/p1/runs');
    expect(tabBar().getAllByRole('link').map((a) => a.textContent)).toEqual(['Data', 'Pipelines', 'Runs', 'Deployments']);
    expect(tabBar().getByRole('link', { name: 'Runs' })).toHaveAttribute('aria-current', 'page');
    fireEvent.click(tabBar().getByRole('button', { name: 'More' }));
    const sheet = within(screen.getByRole('dialog', { name: 'More' }));
    for (const name of ['Projects', 'Overview', 'Saved models', 'Settings', 'Account', 'API keys', 'Help']) {
      expect(sheet.getByRole('link', { name })).toBeInTheDocument();
    }
    expect(sheet.getByRole('button', { name: 'Sign out' })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'More' })).toBeNull();
    expect(tabBar().getByRole('button', { name: 'More' })).toHaveFocus();
  });

  // Owner decision (INT21c): the 9 stable items stay because a 375px phone shows them cleanly:
  // five equal slots (four tabs + More, labels truncate) and every other item in the More sheet,
  // which scrolls within 85% of the screen height.
  it('375px: four tabs + More hold all 9 items once each, and the More sheet scrolls', () => {
    setup('/workspaces/w1/projects/p1/runs');
    const bar = tabBar();
    const tabs = bar.getAllByRole('link').map((a) => a.textContent);
    expect(tabs).toHaveLength(4);
    expect(bar.getAllByRole('button')).toHaveLength(1);
    fireEvent.click(bar.getByRole('button', { name: 'More' }));
    const panel = screen.getByRole('dialog', { name: 'More' });
    const inSheet = within(panel).getAllByRole('link').map((a) => a.textContent);
    const main = ['Start with a question', 'Projects', 'Overview', 'Data', 'Pipelines', 'Runs', 'Saved models', 'Deployments', 'Reports'];
    for (const name of main) {
      expect(tabs.filter((x) => x === name).length + inSheet.filter((x) => x === name).length).toBe(1);
    }
    expect(inSheet).toContain('Feature store');
    expect(panel.className).toMatch(/overflow-y-auto/);
    expect(panel.className).toMatch(/max-h-\[85vh\]/);
  });

  it('workspace level: the same tabs (all links); More holds Settings', () => {
    setup('/workspaces/w1/settings/members');
    expect(tabBar().getByRole('link', { name: 'Pipelines' })).toBeInTheDocument();
    expect(tabBar().getByRole('link', { name: 'Data' })).toBeInTheDocument();
    expect(tabBar().getByRole('link', { name: 'Runs' })).toBeInTheDocument();
    expect(tabBar().getByRole('link', { name: 'Deployments' })).toBeInTheDocument();
    fireEvent.click(tabBar().getByRole('button', { name: 'More' }));
    expect(
      within(screen.getByRole('dialog', { name: 'More' })).getByRole('link', { name: 'Settings' }),
    ).toHaveAttribute('aria-current', 'page');
  });

  it('the More sheet closes after navigating and on backdrop click; locks body scroll', () => {
    setup('/workspaces/w1/projects/p1');
    document.body.style.overflow = 'auto';
    fireEvent.click(tabBar().getByRole('button', { name: 'More' }));
    expect(document.body.style.overflow).toBe('hidden');
    fireEvent.click(within(screen.getByRole('dialog', { name: 'More' })).getByRole('link', { name: 'Saved models' }));
    expect(screen.queryByRole('dialog', { name: 'More' })).toBeNull();
    expect(document.body.style.overflow).toBe('auto');
    fireEvent.click(tabBar().getByRole('button', { name: 'More' }));
    fireEvent.click(screen.getByTestId('sheet-backdrop'));
    expect(screen.queryByRole('dialog', { name: 'More' })).toBeNull();
    document.body.style.overflow = '';
  });
});

describe('<Layout> last-project landing', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.mocked(projectsApi.get).mockReset();
  });

  it('"/" lands on the last project when it still opens', async () => {
    rememberProject('u1', 'w1', 'p9');
    vi.mocked(projectsApi.get).mockResolvedValue({ id: 'p9', name: 'Kept', workspace_id: 'w1' } as never);
    setup('/', { keepStorage: true });
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/workspaces/w1/projects/p9'), {
      timeout: 10000,
    });
    expect(projectsApi.get).toHaveBeenCalledWith('w1', 'p9');
  }, 30000);

  it('a project that is gone is forgotten and the workspace Projects page opens', async () => {
    rememberProject('u1', 'w1', 'p9');
    vi.mocked(projectsApi.get).mockRejectedValue({ response: { status: 404 } });
    setup('/', { keepStorage: true });
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/workspaces\/w1$/), { timeout: 10000 });
    expect(readNavMemory('u1').last).toBeUndefined();
  }, 30000);

  it('without memory and with one workspace opens its Projects page', async () => {
    setup('/');
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent(/^\/workspaces\/w1$/), { timeout: 10000 });
  }, 30000);

  it('without memory and several workspaces stays on the workspace list', () => {
    setup('/', { workspaces: [WS, { id: 'w2', name: 'Other' }] });
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/);
  });

  it('"All workspaces" inside the app shows the list (no redirect)', async () => {
    rememberProject('u1', 'w1', 'p1');
    setup('/workspaces/w1/projects/p1', { keepStorage: true });
    fireEvent.click(sidebar().getByRole('button', { name: /^Project Juice demo/ }));
    fireEvent.click(screen.getByRole('link', { name: 'All workspaces' }));
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/);
  });

  it('remembers the project being visited', () => {
    setup('/workspaces/w1/projects/p1');
    expect(readNavMemory('u1').last).toEqual({ wsId: 'w1', projectId: 'p1' });
  });
});

describe('<Layout> steps', () => {
  it.each([
    '/workspaces/w1/projects/p1/pipeline-studio',
    '/workspaces/w1/datasets?project=p1',
    '/workspaces/w1/projects/p1/runs',
  ])('shows no step bar on %s (steps live inside a pipeline)', (path) => {
    setup(path);
    expect(screen.queryByRole('navigation', { name: 'Project steps' })).toBeNull();
  });
});
