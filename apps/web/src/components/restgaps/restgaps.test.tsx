import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { en, es } from '@/i18n/resources';
import { AuditChainCard } from './AuditChainCard';
import { ValidationOverridesCard } from './ValidationOverridesCard';
import { MyRowSecurityCard } from './MyRowSecurityCard';
import { AgentToolCard } from './AgentToolCard';
import { MemoryRouter } from 'react-router-dom';
import { DataQualityOverviewCard } from './DataQualityOverviewCard';
import { RuntimePoolControl } from '@/components/serving/RuntimePoolControl';
import type { ServingRuntime } from '@/api/types';

const m = vi.hoisted(() => ({
  auditChain: vi.fn(),
  validationOverrides: vi.fn(),
  myRowSecurity: vi.fn(),
  toolManifest: vi.fn(),
  list: vi.fn(),
  overview: vi.fn(),
  validationSummary: vi.fn(),
  deployServing: vi.fn(),
  undeployServing: vi.fn(),
}));

vi.mock('@/api/restGaps', async (orig) => ({
  ...(await orig<typeof import('@/api/restGaps')>()),
  restGapsApi: m,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dataSourcesApi: { list: m.list },
  computePoolsApi: { overview: m.overview },
}));

function wrap(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{ui}</QueryClientProvider>;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('AuditChainCard', () => {
  it('says the log is intact', async () => {
    m.auditChain.mockResolvedValue({
      scope: 'w1',
      status: 'ok',
      entries: 42,
      verified_from_seq: 1,
      head: { seq: 42, hash: 'abc' },
      first_bad: null,
      unchained_rows: 3,
    });
    render(wrap(<AuditChainCard wsId="w1" />));
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(await screen.findByText('The log is intact')).toBeInTheDocument();
    expect(screen.getByText(/Entries checked: 42/)).toBeInTheDocument();
    expect(screen.getByText(/not covered: 3/)).toBeInTheDocument();
  });

  it('shows where the chain breaks', async () => {
    m.auditChain.mockResolvedValue({
      scope: 'w1',
      status: 'broken',
      entries: 10,
      verified_from_seq: 1,
      head: { seq: 6, hash: 'abc' },
      first_bad: { seq: 7, id: 'x', reason: 'hash_mismatch' },
      unchained_rows: 0,
    });
    render(wrap(<AuditChainCard wsId="w1" />));
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(await screen.findByText('The log was altered')).toBeInTheDocument();
    expect(screen.getByText(/entry number 7: the content of an entry changed/)).toBeInTheDocument();
  });
});

describe('ValidationOverridesCard', () => {
  it('lists the overrides, or says there are none', async () => {
    m.validationOverrides.mockResolvedValueOnce([]);
    const first = render(wrap(<ValidationOverridesCard wsId="w1" />));
    expect(await screen.findByText('No override was used.')).toBeInTheDocument();
    first.unmount();
    m.validationOverrides.mockResolvedValueOnce([
      {
        id: 'o1',
        action: 'promote',
        reason: 'Outage, rollback to v3',
        slug: 'churn',
        model: 'churn v3',
        pipeline_id: null,
        deployment_id: null,
        by: { id: 'u1', name: 'Ana', email: 'a@x.io' },
        at: '2026-12-01T10:00:00Z',
      },
    ]);
    render(wrap(<ValidationOverridesCard wsId="w1" />));
    expect(await screen.findByText('Outage, rollback to v3')).toBeInTheDocument();
    expect(screen.getByText('Ana')).toBeInTheDocument();
  });
});

describe('MyRowSecurityCard', () => {
  it('says nothing filters the view', async () => {
    m.myRowSecurity.mockResolvedValue({ enforced: false, role: 'editor', attributes: {}, protected_targets: [] });
    render(wrap(<MyRowSecurityCard wsId="w1" />));
    expect(await screen.findByText('Nothing filters what you see in this workspace.')).toBeInTheDocument();
  });

  it('lists my attributes and the sources that filter me', async () => {
    m.myRowSecurity.mockResolvedValue({
      enforced: true,
      role: 'viewer',
      attributes: { region: ['north', 'east'] },
      protected_targets: ['d1'],
    });
    m.list.mockResolvedValue([{ id: 'd1', name: 'Orders' }]);
    render(wrap(<MyRowSecurityCard wsId="w1" />));
    expect(await screen.findByText('Your view is filtered.')).toBeInTheDocument();
    expect(screen.getByText(/north, east/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('Orders')).toBeInTheDocument());
  });
});

describe('AgentToolCard', () => {
  it('shows the tool name and how to call it', async () => {
    m.toolManifest.mockResolvedValue({
      name: 'deployment:churn',
      title: 'Churn',
      description: 'x',
      invoke: { method: 'POST', path: '/api/v1/deployments/churn/predict', auth: 'workspace', scope: 'predict' },
    });
    render(wrap(<AgentToolCard slug="churn" active />));
    expect(await screen.findByDisplayValue('deployment:churn')).toBeInTheDocument();
    expect(screen.getByText(/POST \/api\/v1\/deployments\/churn\/predict/)).toBeInTheDocument();
  });

  it('does not ask for the definition of an inactive deployment', () => {
    render(wrap(<AgentToolCard slug="churn" active={false} />));
    expect(screen.getByText('Only an active deployment can be used as a tool.')).toBeInTheDocument();
    expect(m.toolManifest).not.toHaveBeenCalled();
  });
});

describe('RuntimePoolControl', () => {
  const runtime = { id: 'r1', name: 'fast', compute_pool_id: null } as unknown as ServingRuntime;
  it('runs a runtime on a serving pool', async () => {
    m.overview.mockResolvedValue({
      pools: [
        { id: 'p1', name: 'gpu-serving', purposes: ['serving'] },
        { id: 'p2', name: 'train-only', purposes: ['training'] },
      ],
    });
    m.deployServing.mockResolvedValue({});
    const changed = vi.fn();
    render(wrap(<RuntimePoolControl runtime={runtime} wsId="w1" onChanged={changed} />));
    const select = await screen.findByRole('combobox', { name: 'Compute pool' });
    expect(screen.queryByRole('option', { name: 'train-only' })).toBeNull();
    await userEvent.selectOptions(select, 'p1');
    await userEvent.click(screen.getByRole('button', { name: 'Run on this pool' }));
    await waitFor(() => expect(m.deployServing).toHaveBeenCalledWith('w1', 'r1', 'p1'));
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it('shows nothing when there is no serving pool', async () => {
    m.overview.mockResolvedValue({ pools: [{ id: 'p2', name: 'train-only', purposes: ['training'] }] });
    render(wrap(<RuntimePoolControl runtime={runtime} wsId="w1" onChanged={() => {}} />));
    await waitFor(() => expect(m.overview).toHaveBeenCalled());
    expect(screen.queryByTestId('runtime-pool')).toBeNull();
  });
});

describe('DataQualityOverviewCard', () => {
  it('lists failing suites first and links to the dataset', async () => {
    m.validationSummary.mockResolvedValue({
      suites: [
        { id: 's1', data_source_id: 'd1', data_source_name: 'Orders', name: 'ids', enabled: true, quarantined_open: 0, last_run: { status: 'pass' } },
        { id: 's2', data_source_id: 'd2', data_source_name: 'Users', name: 'ranges', enabled: true, quarantined_open: 4, last_run: { status: 'fail' } },
      ],
      counts: { pass: 1, warn: 0, fail: 1, error: 0, never: 0 },
      usage: { suites: 2, suites_max: 10, runs_today: 3, runs_per_day_max: 50, quarantined_rows: 4, quarantined_rows_max: 1000 },
    });
    render(wrap(<MemoryRouter><DataQualityOverviewCard wsId="w1" /></MemoryRouter>));
    expect(await screen.findByText('ranges')).toBeInTheDocument();
    expect(screen.queryByText('ids')).toBeNull();
    expect(screen.getByText('Rows set aside: 4')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open the dataset' })).toHaveAttribute('href', '/workspaces/w1/datasets/d2/profile');
    expect(screen.getByText('Suites: 2 of 10, runs today: 3 of 50')).toBeInTheDocument();
  });

  it('shows nothing when there is no suite', async () => {
    m.validationSummary.mockResolvedValue({ suites: [], counts: {}, usage: {} });
    render(wrap(<MemoryRouter><DataQualityOverviewCard wsId="w1" /></MemoryRouter>));
    await waitFor(() => expect(m.validationSummary).toHaveBeenCalled());
    expect(screen.queryByTestId('data-quality-overview')).toBeNull();
  });
});

describe('catalogue', () => {
  it('has the same keys in English and Spanish', () => {
    const keys = (o: unknown, p = ''): string[] =>
      Object.entries(o as Record<string, unknown>).flatMap(([k, v]) =>
        v && typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`],
      );
    expect(keys(es.restgaps).sort()).toEqual(keys(en.restgaps).sort());
  });
});
