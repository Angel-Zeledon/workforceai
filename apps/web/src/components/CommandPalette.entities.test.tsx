import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { CommandPalette } from './CommandPalette';
import { entityCommands } from './CommandPalette.helpers';

const search = vi.hoisted(() => vi.fn());
vi.mock('@/api/entities', async (orig) => ({
  ...(await orig<typeof import('@/api/entities')>()),
  entitiesApi: { search },
}));

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderPalette() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(['projects', 'w1'], []);
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route
            path="*"
            element={
              <>
                <CommandPalette level="workspace" wsId="w1" workspaceName="Studio demo" />
                <Where />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const HITS = [
  { kind: 'data_source', id: 'd1', label: 'orders', group: 'data', url: '/workspaces/w1/datasets/d1', workspace_id: 'w1', project_id: null },
  { kind: 'deployment', id: 'p1', label: 'orders-churn', group: 'serve', url: '/deployments/p1', workspace_id: 'w1', project_id: null },
  { kind: 'pipeline', id: 'x', label: 'no page', group: 'ml', url: null, workspace_id: 'w1', project_id: null },
];

describe('command palette entity search', () => {
  beforeEach(() => {
    window.localStorage.clear();
    search.mockReset();
    search.mockResolvedValue({ query: 'orders', results: HITS, counts: {}, truncated: false, too_short: false });
  });

  it('lists entities of every kind under their group and opens the chosen one', async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard('{Control>}k{/Control}');
    await user.type(screen.getByRole('combobox'), 'orders');
    const opt = await screen.findByRole('option', { name: /orders-churn/ });
    expect(opt).toHaveTextContent('Deployment');
    expect(screen.getByRole('option', { name: /^orders\s*Data source/ })).toBeInTheDocument();
    expect(screen.queryByText('no page')).not.toBeInTheDocument(); // no page, nothing to open
    expect(screen.getByText('Serving')).toBeInTheDocument(); // group header
    await user.click(opt);
    expect(screen.getByTestId('where')).toHaveTextContent('/deployments/p1');
  });

  it('shows what was opened last while the box is empty', async () => {
    const user = userEvent.setup();
    renderPalette();
    await user.keyboard('{Control>}k{/Control}');
    await user.type(screen.getByRole('combobox'), 'orders');
    await user.click(await screen.findByRole('option', { name: /orders-churn/ }));
    await user.keyboard('{Control>}k{/Control}');
    expect(await screen.findByText('Recent')).toBeInTheDocument();
    expect(screen.getAllByRole('option')[0]).toHaveTextContent('orders-churn');
  });
});

describe('entityCommands', () => {
  it('keeps only hits with a page and names their section', () => {
    const cmds = entityCommands(HITS as never, { kind: (k) => `K:${k}`, group: (g) => `G:${g}` });
    expect(cmds.map((c) => [c.to, c.section, c.hint])).toEqual([
      ['/workspaces/w1/datasets/d1', 'G:data', 'K:data_source'],
      ['/deployments/p1', 'G:serve', 'K:deployment'],
    ]);
  });
});
