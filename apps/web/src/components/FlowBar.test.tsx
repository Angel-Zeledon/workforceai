import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { FlowBar } from '@/components/FlowBar';

const api = vi.hoisted(() => ({
  specs: vi.fn(),
  ds: vi.fn(),
  deps: vi.fn(),
  runs: vi.fn(),
}));
vi.mock('@/api/endpoints', () => ({
  pipelineSpecsApi: { listForProject: api.specs },
  dataSourcesApi: { list: api.ds },
  deploymentsApi: { list: api.deps },
  runsApi: { listForProject: api.runs },
}));

function show(routeId: string, url = '/x') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <FlowBar wsId="w1" projectId="p1" routeId={routeId} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  api.specs.mockResolvedValue([{ id: 's1', created_at: '2026-01-01' }]);
  api.ds.mockResolvedValue([{ id: 'd' }]);
  api.deps.mockResolvedValue([]);
  api.runs.mockResolvedValue({
    total: 1,
    items: [{ id: 'r1', status: 'succeeded', best_model_id: 'm', created_at: '2026-01-02' }],
  });
});

describe('FlowBar', () => {
  it('renders the six steps in order, immediately, and links every one', async () => {
    show('project.overview');
    const nav = screen.getByRole('navigation', { name: 'Project steps' });
    const links = Array.from(nav.querySelectorAll('a'));
    expect(links).toHaveLength(6);
    ['Data', 'Pipeline', 'Train', 'Results', 'Deploy', 'Monitor'].forEach((label, i) =>
      expect(links[i]!.textContent).toContain(label),
    );
    await waitFor(() =>
      expect(screen.getByTestId('flowbar-compare')).toHaveAttribute('href', '/runs/r1?tab=leaderboard'),
    );
    expect(screen.getByTestId('flowbar-pipeline')).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/pipeline-studio/s1',
    );
    expect(screen.getByTestId('flowbar-data')).toHaveAttribute('href', '/workspaces/w1/datasets?project=p1');
    expect(screen.getByTestId('flowbar-deploy')).toHaveAttribute('href', '/workspaces/w1/deployments?project=p1');
    expect(links.every((a) => a.getAttribute('href'))).toBe(true);
  });

  it('the step one is in goes up to its list', async () => {
    show('project.pipeline');
    await waitFor(() => expect(screen.getByTestId('flowbar-pipeline')).toHaveAttribute('data-state', 'done'));
    expect(screen.getByTestId('flowbar-pipeline')).toHaveAttribute('href', '/workspaces/w1/projects/p1/pipeline-studio');
  });

  it('marks only the current step with aria-current and done steps with state', async () => {
    show('project.pipeline');
    await waitFor(() => expect(screen.getByTestId('flowbar-data')).toHaveAttribute('data-state', 'done'));
    const current = document.querySelectorAll('[aria-current="step"]');
    expect(current).toHaveLength(1);
    expect(current[0]).toBe(screen.getByTestId('flowbar-pipeline'));
    expect(screen.getByTestId('flowbar-deploy')).toHaveAttribute('data-state', 'next');
  });

  it('follows the route and the run tab', () => {
    show('project.run', '/runs/r1?tab=log');
    expect(screen.getByTestId('flowbar-train')).toHaveAttribute('aria-current', 'step');
  });

  it('has no current step on the overview', () => {
    show('project.overview');
    expect(document.querySelector('[aria-current="step"]')).toBeNull();
  });

  it('is one non-wrapping horizontally scrollable row of fixed height (mobile)', () => {
    show('project.runs');
    const nav = screen.getByTestId('flow-bar');
    expect(nav.className).toContain('overflow-x-auto');
    expect(nav.className).toContain('h-10');
    expect(nav.querySelector('ol')!.className).toContain('w-max');
  });
});
