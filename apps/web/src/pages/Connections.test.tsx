import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { Connections } from './Connections';

const m = vi.hoisted(() => ({
  list: vi.fn(),
  test: vi.fn(),
  del: vi.fn(),
  tables: vi.fn(),
  register: vi.fn(),
  sources: vi.fn(),
  authorize: vi.fn(),
  canWrite: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  connectionsApi: {
    list: m.list,
    test: m.test,
    delete: m.del,
    tables: m.tables,
    registerAsDataSource: m.register,
    shopifyAuthorize: m.authorize,
    shopifySetup: vi.fn().mockResolvedValue({
      redirect_uri: 'https://self.example.org/api/v1/connectors/shopify/callback',
      scopes: [],
    }),
    kinds: vi.fn().mockResolvedValue({ kinds: [], catalogue: [] }),
  },
  dataSourcesApi: { list: m.sources },
  secretsApi: { list: vi.fn().mockResolvedValue([]), create: vi.fn(), delete: vi.fn() },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: m.canWrite.value, isAdmin: m.canWrite.value }),
}));

const conn = {
  id: 'c1',
  workspace_id: 'ws-1',
  name: 'warehouse',
  kind: 'postgres',
  config: { host: 'db' },
  last_tested_at: null,
  last_test_status: 'ok',
  last_test_error: null,
  last_test_error_code: null,
};

function renderPage(path = '/workspaces/ws-1/connections') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/connections" element={<Connections />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.canWrite.value = true;
  m.list.mockResolvedValue([conn]);
  m.sources.mockResolvedValue([]);
  m.del.mockResolvedValue(undefined);
  m.tables.mockResolvedValue({ tables: ['orders'] });
  m.register.mockResolvedValue({ name: 'warehouse:orders' });
});

describe('Connections: Shopify', () => {
  const shop = {
    ...conn,
    id: 's1',
    name: 'client shop',
    kind: 'shopify',
    config: { shop: 'client', auth: 'oauth' },
  };

  it('offers Authorize in Shopify for a client store and starts it', async () => {
    m.list.mockResolvedValue([shop, { ...shop, id: 's2', name: 'own', config: { shop: 'own' } }]);
    m.authorize.mockReturnValue(new Promise(() => {}));
    renderPage();
    const buttons = await screen.findAllByRole('button', { name: 'Authorize in Shopify' });
    expect(buttons).toHaveLength(1); // only the client store needs it
    await userEvent.setup().click(buttons[0]);
    expect(m.authorize).toHaveBeenCalledWith('ws-1', 's1');
    expect(await screen.findByRole('button', { name: 'Opening Shopify…' })).toBeDisabled();
    // The agency copies this install's own redirect URL (from the server, not hard-coded).
    expect(await screen.findByTestId('shopify-redirect-hint')).toHaveTextContent(
      'https://self.example.org/api/v1/connectors/shopify/callback',
    );
  });

  it('warns, without failing, when only 60 days of orders are visible', async () => {
    m.list.mockResolvedValue([
      {
        ...shop,
        config: { shop: 'own' },
        last_test_status: 'ok',
        last_test_error: 'server text',
        last_test_error_code: 'shopify_orders_limited_60d',
      },
    ]);
    renderPage();
    const msg = await screen.findByTestId('connection-test-message');
    expect(msg).toHaveTextContent(/only see orders from the last 60 days/);
    expect(msg.className).toMatch(/amber/);
  });

  it('shows the result of the authorization when Shopify sends the browser back', async () => {
    renderPage('/workspaces/ws-1/connections?shopify_error=shopify_oauth_denied');
    expect(await screen.findByTestId('shopify-authorization-result')).toHaveTextContent(
      'The store did not approve the app.',
    );
  });
});

describe('Connections', () => {
  it('shows the list error instead of a blank page', async () => {
    m.list.mockRejectedValue(new Error('list exploded'));
    renderPage();
    expect(await screen.findByText('list exploded')).toBeInTheDocument();
  });

  it('shows a failed test request', async () => {
    m.test.mockRejectedValue(new Error('test exploded'));
    renderPage();
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Test' }));
    expect(await screen.findByText('test exploded')).toBeInTheDocument();
  });

  it('localises the invalid_config test failure', async () => {
    m.list.mockResolvedValue([
      {
        ...conn,
        last_test_status: 'error',
        last_test_error: 'English server text',
        last_test_error_code: 'invalid_config',
      },
    ]);
    renderPage();
    expect(
      await screen.findByText('The connection settings are not valid. Check the fields and try again.'),
    ).toBeInTheDocument();
    expect(screen.queryByText('English server text')).not.toBeInTheDocument();
  });

  it('hides test, browse and delete from read-only roles', async () => {
    m.canWrite.value = false;
    renderPage();
    await screen.findByText('warehouse');
    expect(screen.queryByRole('button', { name: 'Test' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Browse tables' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
  });

  it('confirms delete in a dialog and lists the data sources that depend on it', async () => {
    const confirmSpy = vi.spyOn(window, 'confirm');
    m.sources.mockResolvedValue([
      { id: 'd1', name: 'orders', config: { connection_id: 'c1' } },
      { id: 'd2', name: 'other', config: { connection_id: 'zzz' } },
    ]);
    renderPage();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Delete' }));
    expect(await screen.findByText(/1 data source uses this connection/)).toBeInTheDocument();
    expect(screen.getByText('orders')).toBeInTheDocument();
    expect(screen.queryByText('other')).not.toBeInTheDocument();
    expect(m.del).not.toHaveBeenCalled();
    const dialog = screen.getByRole('dialog');
    await user.click(
      Array.from(dialog.querySelectorAll('button')).find((b) => b.textContent === 'Delete')!,
    );
    await waitFor(() => expect(m.del).toHaveBeenCalledWith('ws-1', 'c1'));
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it('links to Datasets after registering a table', async () => {
    renderPage();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Browse tables' }));
    await user.selectOptions(await screen.findByRole('combobox'), 'orders');
    await user.click(screen.getByRole('button', { name: 'Register as DataSource' }));
    const link = await screen.findByRole('link', { name: 'View in Datasets' });
    expect(link).toHaveAttribute('href', '/workspaces/ws-1/datasets');
  });
});
