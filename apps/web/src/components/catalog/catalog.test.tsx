import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/catalog', async (orig) => {
  const real = await orig<typeof import('@/api/catalog')>();
  const names = ['list', 'search', 'limits', 'detail', 'putAsset', 'putColumn', 'bulkColumns', 'suggest', 'certify', 'uncertify', 'deprecate', 'terms', 'term', 'createTerm', 'updateTerm', 'deleteTerm', 'linkTerm', 'unlinkTerm'];
  return { ...real, catalogApi: Object.fromEntries(names.map((n) => [n, vi.fn()])) };
});
vi.mock('@/api/endpoints', async (orig) => {
  const real = await orig<typeof import('@/api/endpoints')>();
  return {
    ...real,
    membersApi: {
      ...real.membersApi,
      list: vi.fn().mockResolvedValue([
        { user_id: 'u1', email: 'ana@example.com', display_name: 'Ana', role: 'admin', is_active: true, created_at: '' },
        { user_id: 'u2', email: 'bo@example.com', display_name: null, role: 'member', is_active: true, created_at: '' },
      ]),
    },
  };
});
vi.mock('@/hooks/useWorkspaceAccess', () => ({ useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true, role: 'admin', isLoading: false }) }));
vi.mock('@/components/lineage/LineageSidePanel', () => ({ LineageSidePanel: () => <div data-testid="lineage-panel" /> }));

import { catalogApi, splitTags } from '@/api/catalog';
import type { CatalogDetail, SearchItem } from '@/api/catalog';
import { AssetPanel } from '@/components/catalog/AssetPanel';
import { DatasetCatalogCard } from '@/components/catalog/DatasetCatalogCard';
import { docPercent, partShare, scorePill, sensPill } from '@/components/catalog/helpers';
import { Catalog } from '@/pages/Catalog';

const C = catalogApi as unknown as Record<string, ReturnType<typeof vi.fn>>;

const summary = (over: Partial<SearchItem> = {}): SearchItem => ({
  id: 'd1', name: 'orders', kind: 'postgres', description: 'One row per order.', tags: ['finance'],
  owner: { id: 'u1', name: 'Ana', email: 'ana@example.com' }, steward: null, certification: 'certified', certified_at: null,
  deprecated_at: null, replaced_by_id: null, sensitivity: 'pii', freshness: { status: 'fresh', age_hours: 2, sla_hours: 24, as_of: null },
  contract_status: 'ok', has_contract: true, columns: 3, columns_documented: 2, quality_score: 82,
  usage: { views: 5, viewers: 2, last_viewed_on: '2026-12-13' }, updated_at: null, ...over,
});

const facets = { certification: { certified: 1, none: 1 }, sensitivity: { pii: 1 }, freshness: { fresh: 2 }, tags: { finance: 1 }, owners: [{ id: 'u1', name: 'Ana', email: 'ana@example.com', count: 1 }] };

const detail = (over: Partial<CatalogDetail> = {}): CatalogDetail => ({
  ...summary(), workspace_id: 'ws-1',
  columns_list: [
    { id: 'c1', name: 'email', dtype: 'str', ordinal: 1, description: 'Billing email', tags: [], sensitivity: 'pii', sensitivity_source: 'rule', present: true, terms: [{ id: 't1', name: 'Contact' }] },
    { id: 'c2', name: 'amount', dtype: 'float', ordinal: 2, description: null, tags: [], sensitivity: null, sensitivity_source: null, present: true, terms: [] },
  ],
  terms: [], quality: { score: 82, parts: [{ key: 'freshness', points: 25, max: 25, hint: 'fresh' }, { key: 'contract', points: 25, max: 25, hint: 'ok' }, { key: 'documentation', points: 12, max: 20, hint: 'columns_documented' }] },
  contract: { status: 'ok', enabled: true, checked_at: null, violations: [] },
  certification_detail: { state: 'certified', note: 'Reviewed with finance', certified_by: { id: 'u1', name: 'Ana', email: 'ana@example.com' }, certified_at: '2026-12-12T10:00:00Z', deprecation_note: null, deprecated_at: null, replaced_by: null },
  versions: [], can_certify: true, consumers: { by_kind: { experiment: 1 }, total: 1, downstream: { experiment: [{ kind: 'experiment', id: 'e1', label: 'Churn model', url: '/workspaces/ws-1/projects/p/experiments/e1', hops: 1 }] }, upstream: {}, impact: {}, truncated: false },
  ...over,
});

function setup(ui: ReactNode, url = '/workspaces/ws-1/catalog') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/workspaces/:wsId/catalog" element={ui} />
          <Route path="*" element={ui} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  C.list.mockResolvedValue({ items: [summary(), summary({ id: 'd2', name: 'legacy', certification: 'none', sensitivity: null, owner: null, quality_score: 30, tags: [] })], total: 2, limit: 25, offset: 0, facets });
  C.search.mockResolvedValue({ query: 'email', items: [summary({ matched: [{ type: 'column', id: 'c1', name: 'email', description: 'Billing email' }] })], total: 1, limit: 25, offset: 0, facets, terms: [{ id: 't1', name: 'Contact', definition: 'How to reach a customer', status: 'approved' }] });
  C.detail.mockResolvedValue(detail());
  C.terms.mockResolvedValue({ items: [{ id: 't1', name: 'Contact', definition: 'How to reach a customer', synonyms: [], status: 'approved', owner: null, created_at: null, updated_at: null }, { id: 't2', name: 'Churn', definition: '', synonyms: [], status: 'draft', owner: null, created_at: null, updated_at: null }], total: 2 });
  C.limits.mockResolvedValue({ terms: 2, terms_max: 100, llm_today: 0, llm_per_day_max: 20, classes: [] });
});

describe('pure helpers', () => {
  it('splits tags, scores bars and picks pills', () => {
    expect(splitTags(' Finance, daily ,,finance')).toEqual(['finance', 'daily']);
    expect(partShare({ key: 'freshness', points: 10, max: 25, hint: 'fresh' })).toBeCloseTo(0.4);
    expect(partShare({ key: 'freshness', points: 0, max: 0, hint: 'fresh' })).toBe(0);
    expect(docPercent(2, 3)).toBe(67);
    expect(docPercent(0, 0)).toBe(0);
    expect(scorePill(90)).toBe('pill-success');
    expect(scorePill(60)).toBe('pill-warn');
    expect(scorePill(10)).toBe('pill-danger');
    expect(sensPill('credential')).toBe('pill-danger');
    expect(sensPill(null)).toBe('pill-neutral');
  });
});

describe('Catalog page', () => {
  it('lists datasets with certification, sensitivity, owner and trust score', async () => {
    setup(<Catalog />);
    expect(await screen.findByRole('button', { name: /orders/ })).toBeInTheDocument();
    expect(screen.getByText('Certified')).toBeInTheDocument();
    expect(screen.getByText('Personal data')).toBeInTheDocument();
    expect(screen.getByText('Trust 82')).toBeInTheDocument();
    expect(screen.getByText('Owner: Ana')).toBeInTheDocument();
    expect(screen.getByText('No owner')).toBeInTheDocument();
    expect(screen.getByText('2 datasets')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /about/i }).length).toBeGreaterThan(3); // (?) next to the facets and the search
  });

  it('searches by a column name and shows what matched, with the glossary terms found', async () => {
    const user = userEvent.setup();
    setup(<Catalog />);
    await screen.findByRole('button', { name: /orders/ });
    await user.type(screen.getByLabelText('Search the catalog'), 'email');
    expect(await screen.findByText('Billing email', { exact: false })).toBeInTheDocument();
    await waitFor(() => expect(C.search).toHaveBeenCalled());
    expect(C.search.mock.calls.at(-1)![1]).toMatchObject({ q: 'email' });
    expect(screen.getByRole('button', { name: 'Contact' })).toBeInTheDocument();
  });

  it('narrows the list with a facet and clears it', async () => {
    const user = userEvent.setup();
    setup(<Catalog />);
    await screen.findByRole('button', { name: /orders/ });
    await user.selectOptions(screen.getByLabelText('Certification'), 'certified');
    await waitFor(() => expect(C.list.mock.calls.at(-1)![1]).toMatchObject({ certification: 'certified' }));
    await user.click(screen.getByRole('button', { name: 'Clear filters' }));
    await waitFor(() => expect(C.list.mock.calls.at(-1)![1].certification).toBeUndefined());
  });

  it('opens a dataset from the list and counts the view', async () => {
    const user = userEvent.setup();
    setup(<Catalog />);
    await user.click(await screen.findByRole('button', { name: /orders/ }));
    expect(await screen.findByText('Reviewed with finance')).toBeInTheDocument();
    expect(C.detail).toHaveBeenCalledWith('d1', { lineage: true, track: true });
    expect(screen.getByTestId('lineage-panel')).toBeInTheDocument();
    expect(screen.getByText('Churn model')).toBeInTheDocument();
  });
});

describe('AssetPanel', () => {
  const panel = () => setup(<AssetPanel wsId="ws-1" dataSourceId="d1" canWrite />);

  it('saves description, owner, steward and tags', async () => {
    const user = userEvent.setup();
    C.putAsset.mockResolvedValue(detail());
    panel();
    const desc = await screen.findByLabelText('Description');
    await screen.findAllByRole('option', { name: 'bo@example.com' }); // the member list has loaded
    await user.clear(desc);
    await user.type(desc, 'Orders of the shop');
    await user.selectOptions(screen.getByLabelText('Steward'), 'u2');
    await user.clear(screen.getByLabelText('Tags'));
    await user.type(screen.getByLabelText('Tags'), 'Finance, daily');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(C.putAsset).toHaveBeenCalled());
    expect(C.putAsset).toHaveBeenCalledWith('d1', { description: 'Orders of the shop', owner_id: 'u1', steward_id: 'u2', tags: ['finance', 'daily'] });
  });

  it('describes a column when the field loses focus, and sets its sensitivity', async () => {
    const user = userEvent.setup();
    C.putColumn.mockResolvedValue({});
    panel();
    const field = await screen.findByLabelText('Description of amount');
    await user.type(field, 'Total in euros');
    await user.tab();
    await waitFor(() => expect(C.putColumn).toHaveBeenCalledWith('d1', 'amount', { description: 'Total in euros' }));
    await user.selectOptions(screen.getByLabelText('Sensitivity of amount'), 'financial');
    await waitFor(() => expect(C.putColumn).toHaveBeenCalledWith('d1', 'amount', { sensitivity: 'financial' }));
    expect(screen.getByText('from a rule')).toBeInTheDocument();
  });

  it('links a glossary term to a column and removes one', async () => {
    const user = userEvent.setup();
    C.linkTerm.mockResolvedValue({});
    C.unlinkTerm.mockResolvedValue({});
    panel();
    await user.selectOptions(await screen.findByLabelText('Add a glossary term to amount'), 't2');
    await waitFor(() => expect(C.linkTerm).toHaveBeenCalledWith('t2', 'column', 'c2'));
    await user.click(screen.getByRole('button', { name: 'Remove Contact from email' }));
    await waitFor(() => expect(C.unlinkTerm).toHaveBeenCalledWith('t1', 'column', 'c1'));
  });

  it('suggests classes, applies only the ones accepted and says where they came from', async () => {
    const user = userEvent.setup();
    C.suggest.mockResolvedValue({
      data_source_id: 'd1', llm_fallback: 'no_llm', summary: '',
      suggestions: [
        { column: 'dob', sensitivity: 'pii', source: 'rule', rule: 'birth', basis: 'name' },
        { column: 'iban', sensitivity: 'financial', source: 'rule', rule: 'card', basis: 'name' },
      ],
    });
    C.bulkColumns.mockResolvedValue({ updated: 1 });
    panel();
    await user.click(await screen.findByRole('button', { name: 'Also ask the LLM' }));
    expect(C.suggest).toHaveBeenCalledWith('d1', true);
    expect(await screen.findByText(/No LLM is configured/)).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: 'Accept the suggestion for iban' })); // untick one
    await user.click(screen.getByRole('button', { name: 'Apply 1 selected' }));
    await waitFor(() => expect(C.bulkColumns).toHaveBeenCalled());
    expect(C.bulkColumns).toHaveBeenCalledWith('d1', [{ column: 'dob', sensitivity: 'pii', sensitivity_source: 'rule' }]);
  });

  it('certifies with a note and deprecates with a replacement', async () => {
    const user = userEvent.setup();
    C.detail.mockResolvedValue(detail({ certification: 'none', certification_detail: { ...detail().certification_detail, state: 'none', note: null, certified_by: null } }));
    C.certify.mockResolvedValue(detail());
    C.deprecate.mockResolvedValue(detail());
    panel();
    const bar = await screen.findByTestId('certification');
    await user.click(within(bar).getByRole('button', { name: 'Certify' }));
    await user.type(screen.getByLabelText('Note'), 'Checked');
    await user.click(screen.getByRole('button', { name: 'Certify dataset' }));
    await waitFor(() => expect(C.certify).toHaveBeenCalledWith('d1', 'Checked'));
    await user.click(within(bar).getByRole('button', { name: 'Deprecate' }));
    const replaced = await screen.findByLabelText('Replaced by');
    await screen.findByRole('option', { name: 'legacy' });
    await user.selectOptions(replaced, 'd2');
    await user.click(screen.getByRole('button', { name: 'Deprecate dataset' }));
    await waitFor(() => expect(C.deprecate).toHaveBeenCalledWith('d1', { note: '', replaced_by_id: 'd2' }));
  });

  it('hides the certification actions from people who cannot certify, and explains why', async () => {
    C.detail.mockResolvedValue(detail({ can_certify: false }));
    panel();
    expect(await screen.findByText(/Only a workspace admin, the owner or the steward/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Deprecate' })).not.toBeInTheDocument();
  });

  it('explains the trust score part by part', async () => {
    panel();
    const trust = (await screen.findByText('Data contract')).closest('li')!;
    expect(trust).toHaveTextContent('25 / 25');
    expect(screen.getByText('Share of columns with a description, plus the dataset description.')).toBeInTheDocument();
  });
});

describe('DatasetCatalogCard', () => {
  it('shows trust, owner and what is missing, and warns about a deprecated dataset with its replacement', async () => {
    C.detail.mockResolvedValue(
      detail({
        certification: 'deprecated', description: null, owner: null,
        certification_detail: { ...detail().certification_detail, state: 'deprecated', replaced_by: { id: 'd9', name: 'orders_v2' }, deprecation_note: 'Moved to the new warehouse' },
      }),
    );
    setup(<DatasetCatalogCard wsId="ws-1" dataSourceId="d1" />);
    expect(await screen.findByRole('alert')).toHaveTextContent('This dataset is deprecated.');
    expect(screen.getByRole('link', { name: 'orders_v2' })).toHaveAttribute('href', '/workspaces/ws-1/datasets/d9');
    expect(screen.getByText(/Still missing: a description, an owner/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open in the catalog' })).toHaveAttribute('href', '/workspaces/ws-1/catalog?asset=d1');
    expect(C.detail).toHaveBeenCalledWith('d1', { lineage: false, track: true });
  });

  it('renders nothing when the catalog cannot be read', async () => {
    C.detail.mockRejectedValue(new Error('403'));
    setup(<DatasetCatalogCard wsId="ws-1" dataSourceId="d1" />);
    await waitFor(() => expect(C.detail).toHaveBeenCalled());
    expect(screen.queryByText('Trusted data')).not.toBeInTheDocument();
  });
});

describe('Glossary tab', () => {
  it('creates a term and links a dataset to it', async () => {
    const user = userEvent.setup();
    C.createTerm.mockResolvedValue({ id: 't3', name: 'Active customer', definition: '', synonyms: [], status: 'draft', owner: null, created_at: null, updated_at: null, targets: [] });
    C.term.mockResolvedValue({ id: 't1', name: 'Contact', definition: 'How to reach a customer', synonyms: ['reach'], status: 'approved', owner: null, created_at: null, updated_at: null, targets: [{ kind: 'column', id: 'c1', label: 'orders.email', data_source_id: 'd1' }] });
    C.linkTerm.mockResolvedValue({});
    setup(<Catalog />, '/workspaces/ws-1/catalog?tab=glossary');
    expect(await screen.findByText('2 of 100 terms')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'New term' }));
    await user.type(screen.getByLabelText('Term'), 'Active customer');
    await user.type(screen.getByLabelText('Definition'), 'Bought in the last 90 days');
    await user.type(screen.getByLabelText('Synonyms'), 'Live customer, buyer');
    await user.click(screen.getByRole('button', { name: 'Create term' }));
    await waitFor(() => expect(C.createTerm).toHaveBeenCalled());
    expect(C.createTerm.mock.calls[0]![1]).toMatchObject({ name: 'Active customer', definition: 'Bought in the last 90 days', synonyms: ['Live customer', 'buyer'], status: 'draft' });
    // an existing term shows what it defines and can be linked to a dataset
    await user.click(await screen.findByRole('button', { name: /Contact/ }));
    expect(await screen.findByRole('link', { name: 'orders.email' })).toHaveAttribute('href', '/workspaces/ws-1/catalog?asset=d1');
    const link = screen.getByLabelText('Link a dataset…');
    await screen.findByRole('option', { name: 'legacy' });
    await user.selectOptions(link, 'd2');
    await waitFor(() => expect(C.linkTerm).toHaveBeenCalledWith('t1', 'dataset', 'd2'));
  });
});
