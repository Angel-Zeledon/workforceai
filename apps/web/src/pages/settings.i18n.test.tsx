/**
 * No-raw-literal coverage for the `settings` namespace: Connections (+ the
 * shared connection form), Secrets, LLM settings, API keys, Usage & plan and
 * the plan-limit notice.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError, AxiosHeaders } from 'axios';
import type { ReactNode } from 'react';
import { Connections } from '@/pages/Connections';
import { Secrets } from '@/pages/Secrets';
import { LLMSettings } from '@/pages/LLMSettings';
import { ApiKeysPanel } from '@/pages/ApiKeysScreen';
import { UsagePlan } from '@/pages/UsagePlan';
import { PlanLimitNotice } from '@/components/PlanLimitNotice';
import { setLanguage } from '@/i18n';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import type { BillingOverview, PlanLimits } from '@/api/types';

const m = vi.hoisted(() => ({
  connections: vi.fn(),
  tables: vi.fn(),
  secrets: vi.fn(),
  llm: vi.fn(),
  testLlm: vi.fn(),
  apiKeys: vi.fn(),
  billing: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  connectionsApi: {
    list: () => m.connections(),
    kinds: () =>
      Promise.resolve({
        kinds: ['postgres', 'snowflake'],
        catalogue: [
          { kind: 'postgres', maturity: 'stable' },
          { kind: 'snowflake', maturity: 'experimental' },
        ],
      }),
    tables: () => m.tables(),
    test: vi.fn(),
    delete: vi.fn(),
    create: vi.fn(),
    registerAsDataSource: vi.fn(),
  },
  membersApi: { list: vi.fn().mockResolvedValue([]) },
  secretsApi: { list: () => m.secrets(), create: vi.fn(), delete: vi.fn() },
  llmApi: {
    getSettings: () => m.llm(),
    testConnection: () => m.testLlm(),
    upsertSettings: vi.fn(),
    deleteSettings: vi.fn(),
  },
  apiKeysApi: { list: () => m.apiKeys(), create: vi.fn(), revoke: vi.fn() },
  billingApi: {
    get: () => m.billing(),
    checkout: vi.fn(),
    portal: vi.fn(),
    payments: () => Promise.resolve([]),
  },
  workspacesApi: {
    get: () => Promise.resolve({ id: 'ws-1', name: 'Demo', description: null, created_at: '', created_by: 'u' }),
  },
}));
// Shared chrome owned elsewhere; this file covers the settings strings only.

function at(path: string, route: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={route} element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

/** Dates rendered by `formatDate` (en-US month names are data, not copy). */
const DATE = /[A-Z][a-z]{2} \d{1,2}, \d{4}/;
/** Byte sizes from `formatBytes`: number + universal unit symbol. */
const BYTES = /(\/ )?[\d.,]+ (B|KB|MB|GB|TB)/;
/** Product names shown as connector kinds. */
const PRODUCTS = ['PostgreSQL', 'MySQL', 'SQL Server', 'Oracle', 'Amazon Redshift', 'Snowflake', 'BigQuery', 'Shopify', 'WooCommerce', 'HubSpot', 'Klaviyo', 'Holded'];
/** Technical example values in the connection-form placeholders. */
const EXAMPLE_VALUES = ['localhost', 'pycaret', 'public', 'org-account', 'PUBLIC'];

const CONN = {
  id: 'c1',
  workspace_id: 'ws-1',
  name: 'warehouse',
  kind: 'snowflake',
  config: { account: 'acme' },
  secret_id: null,
  last_tested_at: '2026-11-12T10:00:00Z',
  last_test_status: 'ok',
  last_test_error: null,
  created_at: null,
  created_by: 'u',
};

beforeEach(() => {
  useAuthStore.setState({ user: { id: 'u1', is_superuser: true } as never });
  vi.clearAllMocks();
  m.connections.mockResolvedValue([]);
  m.secrets.mockResolvedValue([]);
  m.apiKeys.mockResolvedValue([]);
});

describe('no raw literals (settings)', () => {
  it('connections: empty state', async () => {
    renderPseudo(<Connections />, { wrapper: at('/workspaces/ws-1/connections', '/workspaces/:wsId/connections') });
    await screen.findByText(pseudo('No connections'));
    expectNoRawLiterals();
  });

  it('connections: loaded list, new-connection dialog and browse-tables dialog', async () => {
    m.connections.mockResolvedValue([CONN]);
    m.secrets.mockResolvedValue([{ id: 's1', name: 'wh-pass', kind: 'db_password' }]);
    m.tables.mockResolvedValue({ connection_id: 'c1', kind: 'snowflake', tables: ['ORDERS', 'USERS'] });
    renderPseudo(<Connections />, { wrapper: at('/workspaces/ws-1/connections', '/workspaces/:wsId/connections') });
    await screen.findByText('warehouse');
    await screen.findByText(pseudo('Experimental'));
    expectNoRawLiterals(document.body, { allow: ['warehouse', 'snowflake', 'account=acme'] });

    await userEvent.click(screen.getByRole('button', { name: pseudo('New connection') }));
    await screen.findByText(pseudo('Credentials'));
    expectNoRawLiterals(document.body, {
      allow: ['warehouse', 'snowflake', 'account=acme', 'wh-pass', 'prod-postgres', ...PRODUCTS, ...EXAMPLE_VALUES],
    });
    await userEvent.click(screen.getByRole('button', { name: pseudo('Cancel') }));

    await userEvent.click(screen.getByRole('button', { name: pseudo('Browse tables') }));
    await screen.findByText(pseudo('2 tables in this connection.'));
    expectNoRawLiterals(document.body, { allow: ['warehouse', 'snowflake', 'account=acme', 'ORDERS', 'USERS'] });
  });

  it('connections: a classified test failure is shown in the reader language', async () => {
    m.connections.mockResolvedValue([
      {
        ...CONN,
        last_test_status: 'error',
        last_test_error: 'Authentication failed. Check the user name and the password or key.',
        last_test_error_code: 'auth_failed',
      },
      {
        ...CONN,
        id: 'c2',
        name: 'lake',
        last_test_status: 'error',
        // A server-written message without a code (an invalid name) is shown as sent.
        last_test_error: 'The port must be a number.',
        last_test_error_code: null,
      },
    ]);
    renderPseudo(<Connections />, { wrapper: at('/workspaces/ws-1/connections', '/workspaces/:wsId/connections') });
    expect(
      await screen.findByText(pseudo('Authentication failed. Check the user name and the password or key.')),
    ).toBeInTheDocument();
    expect(screen.getByText('The port must be a number.')).toBeInTheDocument();
  });

  it('connections: per-kind hints for a read-only login', async () => {
    renderPseudo(<Connections />, { wrapper: at('/workspaces/ws-1/connections', '/workspaces/:wsId/connections') });
    await userEvent.click(await screen.findByRole('button', { name: pseudo('New connection') }));
    await userEvent.selectOptions(screen.getByDisplayValue('PostgreSQL'), 'bigquery');
    await screen.findByText(pseudo('Service-account key (JSON)'), { exact: false });
    expectNoRawLiterals(document.body, {
      allow: [...PRODUCTS, ...EXAMPLE_VALUES, 'prod-postgres', 'my-project', '{"type": "service_account", ...}'],
    });
  });

  it('secrets: empty state, list and the new-secret dialog', async () => {
    const { unmount } = renderPseudo(<Secrets />, {
      wrapper: at('/workspaces/ws-1/secrets', '/workspaces/:wsId/secrets'),
    });
    await screen.findByText(pseudo('No secrets yet'));
    expectNoRawLiterals();
    unmount();

    m.secrets.mockResolvedValue([
      { id: 's1', workspace_id: 'ws-1', name: 'pg-pass', kind: 'db_password', last4: 'wxyz', created_at: '2026-11-12T10:00:00Z', created_by: 'u' },
    ]);
    renderPseudo(<Secrets />, { wrapper: at('/workspaces/ws-1/secrets', '/workspaces/:wsId/secrets') });
    await screen.findByText('pg-pass');
    await userEvent.click(screen.getByRole('button', { name: pseudo('New secret') }));
    await screen.findByText(pseudo('Value (not echoed back after save)'));
    expectNoRawLiterals(document.body, {
      allow: ['pg-pass', 'db_password', '••••wxyz', DATE, 'prod-postgres-password'],
    });
  });

  it('LLM settings: no key on file', async () => {
    m.llm.mockResolvedValue(null);
    renderPseudo(<LLMSettings />, { wrapper: at('/workspaces/ws-1/llm', '/workspaces/:wsId/llm') });
    await screen.findByText(pseudo('No API key on file'));
    expectNoRawLiterals(document.body, { allow: ['Demo', 'claude-sonnet-4-6', 'sk-ant-…'] });
  });

  it('LLM settings: key on file and a test result', async () => {
    m.llm.mockResolvedValue({
      id: 'l1',
      workspace_id: 'ws-1',
      provider: 'anthropic',
      base_url: null,
      model_name: 'claude-sonnet-4-6',
      enabled: true,
      config: null,
      has_api_key: true,
      created_at: new Date(Date.now() - 3_600_000).toISOString(),
      created_by: 'u',
    });
    m.testLlm.mockResolvedValue({ ok: true, provider: 'anthropic', model_name: 'claude-sonnet-4-6', error: null, latency_ms: 412 });
    renderPseudo(<LLMSettings />, { wrapper: at('/workspaces/ws-1/llm', '/workspaces/:wsId/llm') });
    await screen.findByText(pseudo('API key on file'));
    await userEvent.click(screen.getByRole('button', { name: pseudo('Test connection') }));
    await screen.findByText(/connected in 412 ms/);
    expectNoRawLiterals(document.body, { allow: ['Demo', 'claude-sonnet-4-6'] });
  });

  it('API keys: empty and with keys', async () => {
    const { unmount } = renderPseudo(<ApiKeysPanel />, { wrapper: at('/account/api-keys', '/account/api-keys') });
    await screen.findByText(pseudo('No API keys yet. Create one above.'));
    expectNoRawLiterals(document.body, { allow: ['ci-bot, laptop-local, ...'] });
    unmount();

    const base = { workspace_id: null, scopes: null, last_used_at: null, created_at: '2026-11-01T10:00:00Z' };
    m.apiKeys.mockResolvedValue([
      { ...base, id: 'k1', name: 'laptop', prefix: 'pck_a', expires_at: null, revoked_at: null },
      { ...base, id: 'k2', name: 'old-ci', prefix: 'pck_b', expires_at: '2026-11-05T10:00:00Z', revoked_at: '2026-11-06T10:00:00Z' },
    ]);
    renderPseudo(<ApiKeysPanel />, { wrapper: at('/account/api-keys', '/account/api-keys') });
    await screen.findByText('laptop');
    expectNoRawLiterals(document.body, {
      allow: ['laptop', 'old-ci', 'pck_a…', 'pck_b…', DATE, 'ci-bot, laptop-local, ...'],
    });
  });

  it('usage & plan: self-hosted and hosted with plans', async () => {
    const FREE: PlanLimits = {
      max_dataset_bytes: 25 * 1024 * 1024,
      max_datasets: 10,
      max_concurrent_trials: 25,
      max_storage_bytes: 1024 ** 3,
      max_members: 3,
      gpu: false,
    };
    const usage = (max: number | null): BillingOverview['usage'] => [
      { key: 'datasets', label: 'Datasets', current: 4, max: max === null ? null : 10, unit: 'count' },
      { key: 'storage', label: 'Storage', current: 2048, max: max === null ? null : 1024 ** 3, unit: 'bytes' },
      { key: 'concurrent_trials', label: 'Concurrent trials', current: 0, max, unit: 'count' },
      { key: 'members', label: 'Members', current: 2, max, unit: 'count' },
    ];
    const selfHosted: BillingOverview = {
      workspace_id: 'ws-1',
      plan: 'self_hosted',
      plan_label: 'Self-hosted',
      plan_status: null,
      billing_enabled: false,
      can_manage: false,
      has_subscription: false,
      limits: null,
      usage: usage(null),
      artifact_bytes: 1024,
      dataset_bytes: 1024,
      plans: [],
      providers: [],
      subscription_provider: null,
      period_end: null,
      cancel_at_period_end: false,
      onvo_mode: null,
    };
    m.billing.mockResolvedValue(selfHosted);
    const wrapper = at('/workspaces/ws-1/billing?checkout=success', '/workspaces/:wsId/billing');
    const { unmount } = renderPseudo(<UsagePlan />, { wrapper });
    await screen.findByText(pseudo('Self-hosted — no limits'));
    expectNoRawLiterals(document.body, { allow: ['Demo', BYTES] });
    unmount();

    m.billing.mockResolvedValue({
      ...selfHosted,
      plan: 'pro',
      plan_label: 'Pro',
      plan_status: 'active',
      billing_enabled: true,
      can_manage: true,
      has_subscription: true,
      providers: ['stripe'],
      subscription_provider: 'stripe',
      limits: { ...FREE, gpu: true },
      usage: usage(25),
      plans: [
        { id: 'free', label: 'Free', price_label: null, limits: FREE, is_current: false, purchasable: false, providers: [] },
        { id: 'pro', label: 'Pro', price_label: 'Price set by operator', limits: { ...FREE, gpu: true }, is_current: true, purchasable: true, providers: ['stripe'] },
        { id: 'team', label: 'Team', price_label: 'Price set by operator', limits: { ...FREE, max_members: null, gpu: true }, is_current: false, purchasable: true, providers: ['stripe'] },
      ],
    } satisfies BillingOverview);
    renderPseudo(<UsagePlan />, { wrapper });
    await screen.findByText(pseudo('Checkout complete. Your plan changes as soon as the payment provider confirms the subscription.'));
    expect(screen.getByRole('meter', { name: pseudo('⟦Datasets⟧ usage') })).toBeInTheDocument();
    // Plan labels and the operator's price text come from the server's settings.
    expectNoRawLiterals(document.body, { allow: ['Demo', 'Free', 'Pro', 'Team', 'Price set by operator', BYTES] });
  });

  it('plan-limit notice', () => {
    const config = { headers: new AxiosHeaders() };
    const message = 'Limit reached — Members: 3 of 3 on the Free plan.';
    const err = new AxiosError('Request failed', 'ERR_BAD_REQUEST', config, null, {
      status: 402,
      statusText: '',
      headers: {},
      config,
      data: { detail: { code: 'plan_limit', limit: 'members', current: 3, max: 3, plan: 'free', message } },
    });
    renderPseudo(
      <MemoryRouter>
        <PlanLimitNotice error={err} workspaceId="ws-1" />
      </MemoryRouter>,
    );
    expect(screen.getByRole('link', { name: pseudo('View usage & plan') })).toBeInTheDocument();
    // The limit sentence is server text (stays English by design).
    expectNoRawLiterals(document.body, { allow: [message] });
  });
});

describe('Spanish (settings)', () => {
  it('secrets page renders in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(<Secrets />, { wrapper: at('/workspaces/ws-1/secrets', '/workspaces/:wsId/secrets') });
    expect(await screen.findByText('Todavía no hay secretos')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Nuevo secreto' })).toBeInTheDocument();
  });
});
