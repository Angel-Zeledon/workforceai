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

const m = vi.hoisted(() => ({
  auditChain: vi.fn(),
  validationOverrides: vi.fn(),
  myRowSecurity: vi.fn(),
  toolManifest: vi.fn(),
  list: vi.fn(),
}));

vi.mock('@/api/restGaps', async (orig) => ({
  ...(await orig<typeof import('@/api/restGaps')>()),
  restGapsApi: m,
}));
vi.mock('@/api/endpoints', async (orig) => ({
  ...(await orig<typeof import('@/api/endpoints')>()),
  dataSourcesApi: { list: m.list },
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

describe('catalogue', () => {
  it('has the same keys in English and Spanish', () => {
    const keys = (o: unknown, p = ''): string[] =>
      Object.entries(o as Record<string, unknown>).flatMap(([k, v]) =>
        v && typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`],
      );
    expect(keys(es.restgaps).sort()).toEqual(keys(en.restgaps).sort());
  });
});
