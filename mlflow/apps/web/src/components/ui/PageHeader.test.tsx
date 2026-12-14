import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { ReactNode } from 'react';
import { Rocket } from 'lucide-react';
import { PageHeader } from './PageHeader';
import { BreadcrumbHost } from '@/nav/Breadcrumbs';

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: vi.fn(async () => ({ id: 'w1', name: 'Studio demo' })) },
  projectsApi: { get: vi.fn(async () => ({ id: 'p1', workspace_id: 'w1', name: 'Juice demo' })) },
  dataSourcesApi: { get: vi.fn() },
  deploymentsApi: { get: vi.fn() },
  experimentsApi: { get: vi.fn() },
  pipelineSpecsApi: { get: vi.fn() },
  registryApi: { get: vi.fn() },
  runsApi: { get: vi.fn() },
  trialsApi: { get: vi.fn() },
}));

function wrap(ui: ReactNode, path = '/workspaces/w1/projects/p1/notebooks') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function setViewport(desktop: boolean) {
  Object.defineProperty(window, 'matchMedia', {
    configurable: true,
    writable: true,
    value: (q: string) => ({
      matches: desktop,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    }),
  });
}

afterEach(() => {
  delete (window as { matchMedia?: unknown }).matchMedia;
});

const noop = () => {};

describe('<PageHeader> v2', () => {
  it('renders title, status (outside the heading), meta, actions in order', () => {
    wrap(
      <PageHeader
        title="Run #a1b2c3"
        status={<span>Succeeded</span>}
        meta={<a href="/p">Pipeline A v3</a>}
        primary={{ label: 'Deploy best model', icon: Rocket, onClick: noop }}
        secondary={[{ label: 'Train again', onClick: noop }]}
        overflow={[{ label: 'Download artifacts', onSelect: noop }]}
      />,
    );
    expect(screen.getByRole('heading', { level: 1, name: 'Run #a1b2c3' })).toBeInTheDocument();
    expect(screen.getByText('Succeeded')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Pipeline A v3' })).toBeInTheDocument();
    const buttons = screen.getAllByRole('button').map((b) => b.textContent || b.getAttribute('aria-label'));
    expect(buttons).toEqual(['Train again', 'Deploy best model', 'More actions']);
    expect(screen.getByRole('button', { name: 'Deploy best model' }).className).toContain('bg-accent-600');
  });

  it('caps secondary actions at 2; extras go to the overflow', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    const user = userEvent.setup();
    wrap(
      <PageHeader
        title="Model candidate"
        secondary={[
          { label: 'Compare', onClick: noop },
          { label: 'Improve', menu: [{ label: 'Tune', onSelect: noop }] },
          { label: 'Export card', onClick: noop },
        ]}
      />,
    );
    expect(screen.getByRole('button', { name: 'Compare' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Improve' })).toHaveAttribute('aria-haspopup', 'menu');
    expect(screen.queryByRole('button', { name: 'Export card' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'More actions' }));
    expect(screen.getByRole('menuitem', { name: 'Export card' })).toBeInTheDocument();
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('under md, secondary actions fold into the overflow; primary stays', async () => {
    setViewport(false);
    const user = userEvent.setup();
    wrap(
      <PageHeader
        title="Pipeline A"
        primary={{ label: 'Train 7 algorithms', onClick: noop }}
        secondary={[
          { label: 'Save', onClick: noop },
          { label: 'Improve', menu: [{ label: 'Tune', onSelect: noop }] },
        ]}
        overflow={[{ label: 'Delete', destructive: true, onSelect: noop }]}
      />,
    );
    expect(screen.getByRole('button', { name: 'Train 7 algorithms' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'More actions' }));
    expect(screen.getAllByRole('menuitem').map((m) => m.textContent)).toEqual(['Save', 'Tune', 'Delete']);
    expect(screen.getByRole('group', { name: 'Improve' })).toBeInTheDocument();
  });

  it('a `to` action is a link styled as a button', () => {
    wrap(<PageHeader title="Runs" primary={{ label: 'Open pipelines', to: '/pipelines' }} />);
    expect(screen.getByRole('link', { name: 'Open pipelines' })).toHaveAttribute('href', '/pipelines');
  });

  it('renders the registry breadcrumb inline until the shell hosts it', async () => {
    wrap(<PageHeader title="Notebooks" primary={{ label: 'New notebook', onClick: noop }} />);
    const nav = await screen.findByRole('navigation', { name: 'Breadcrumb' });
    expect(await within(nav).findByRole('link', { name: 'Studio demo' })).toHaveAttribute('href', '/workspaces/w1');
    expect(await within(nav).findByRole('link', { name: 'Juice demo' })).toBeInTheDocument();
    expect(within(nav).getByText('Notebooks')).toHaveAttribute('aria-current', 'page');
  });

  it('does not render it inside <BreadcrumbHost>, nor for v1 headers', () => {
    wrap(
      <>
        <BreadcrumbHost>
          <PageHeader title="A" primary={{ label: 'Go', onClick: noop }} />
        </BreadcrumbHost>
        <PageHeader title="B" subtitle="legacy" actions={<button type="button">Old</button>} />
      </>,
    );
    expect(screen.queryByRole('navigation', { name: 'Breadcrumb' })).not.toBeInTheDocument();
    expect(screen.getByText('legacy')).toBeInTheDocument();
  });

  it('renders the tabs slot', () => {
    wrap(<PageHeader title="Run" tabs={<div role="tablist" aria-label="Run views" />} />);
    expect(screen.getByRole('tablist', { name: 'Run views' })).toBeInTheDocument();
  });
});
