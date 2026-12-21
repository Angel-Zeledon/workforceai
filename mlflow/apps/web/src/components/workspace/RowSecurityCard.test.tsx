import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const m = vi.hoisted(() => ({
  policies: vi.fn(),
  createPolicy: vi.fn(),
  patchPolicy: vi.fn(),
  deletePolicy: vi.fn(),
  attributes: vi.fn(),
  setAttributes: vi.fn(),
  preview: vi.fn(),
  embedTokens: vi.fn(),
  createEmbedToken: vi.fn(),
  revokeEmbedToken: vi.fn(),
  sources: vi.fn(),
}));

vi.mock('@/api/rowSecurity', async (orig) => ({
  ...(await orig<typeof import('@/api/rowSecurity')>()),
  rowSecurityApi: {
    policies: m.policies,
    createPolicy: m.createPolicy,
    patchPolicy: m.patchPolicy,
    deletePolicy: m.deletePolicy,
    attributes: m.attributes,
    setAttributes: m.setAttributes,
    preview: m.preview,
    embedTokens: m.embedTokens,
    createEmbedToken: m.createEmbedToken,
    revokeEmbedToken: m.revokeEmbedToken,
  },
}));
vi.mock('@/api/endpoints', () => ({ dataSourcesApi: { list: m.sources } }));

import { buildPolicy, describeValue, RowSecurityCard } from './RowSecurityCard';
import { EmbedTokensCard } from './EmbedTokensCard';
import { formatAttributes, iframeSnippet, parseAttributes, splitList } from '@/api/rowSecurity';

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  m.policies.mockResolvedValue([]);
  m.attributes.mockResolvedValue([
    { user_id: 'u1', email: 'v1@example.com', role: 'viewer', attributes: { region: ['north'] } },
  ]);
  m.embedTokens.mockResolvedValue([]);
  m.sources.mockResolvedValue([{ id: 'ds1', name: 'Sales' }]);
});

describe('helpers', () => {
  it('splits lists and parses attributes', () => {
    expect(splitList('a, b ; a\n c')).toEqual(['a', 'b', 'c']);
    expect(parseAttributes('Region=north, south\nbad line\n=x\ngroup=emea')).toEqual({
      region: ['north', 'south'],
      group: ['emea'],
    });
    expect(formatAttributes({ region: ['n', 's'] })).toBe('region=n, s');
  });

  it('builds a policy only when complete', () => {
    const base = {
      name: 'Reps',
      dataSource: 'ds1',
      column: 'region',
      op: 'in' as const,
      kind: 'attr' as const,
      attr: 'Region',
      literal: '',
      subjectType: 'role' as const,
      subjectIds: 'viewer, service_account',
    };
    expect(buildPolicy(base)).toMatchObject({
      target_id: 'ds1',
      value_source: { attr: 'region' },
      subjects: [
        { type: 'role', id: 'viewer' },
        { type: 'role', id: 'service_account' },
      ],
    });
    expect(buildPolicy({ ...base, attr: '' })).toBeNull();
    expect(buildPolicy({ ...base, kind: 'literal', literal: '' })).toBeNull();
    expect(buildPolicy({ ...base, kind: 'literal', literal: 'a, b' })?.value_source).toEqual({ literal: ['a', 'b'] });
    expect(buildPolicy({ ...base, subjectIds: '' })).toBeNull();
    expect(describeValue({ literal: ['a', 'b'] })).toBe('a, b');
  });

  it('escapes the iframe snippet', () => {
    const s = iframeSnippet('https://x.test/e?a=1&b="2"<');
    expect(s).toContain('&amp;');
    expect(s).toContain('&quot;');
    expect(s).not.toContain('<"');
  });
});

describe('RowSecurityCard', () => {
  it('lists rules and creates one', async () => {
    m.policies.mockResolvedValue([
      {
        id: 'p1', name: 'By region', target_id: 'ds1', column: 'region', op: 'in', enabled: true,
        value_source: { attr: 'region' }, subjects: [{ type: 'role', id: 'viewer' }],
      },
    ]);
    m.createPolicy.mockResolvedValue({});
    wrap(<RowSecurityCard wsId="ws1" />);
    expect(await screen.findByText('By region')).toBeInTheDocument();
    expect(screen.getByText('role:viewer')).toBeInTheDocument();
    const user = userEvent.setup();
    const add = screen.getByRole('button', { name: /add rule/i });
    expect(add).toBeDisabled();
    await user.type(screen.getByLabelText('Name'), 'Reps');
    await user.selectOptions(screen.getAllByLabelText('Data source', { selector: 'select' })[0], 'ds1');
    await user.type(screen.getByLabelText('Column'), 'region');
    await user.type(screen.getByLabelText('Attribute name'), 'region');
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    await waitFor(() => expect(m.createPolicy).toHaveBeenCalled());
    expect(m.createPolicy.mock.calls[0]).toEqual([
      'ws1',
      expect.objectContaining({ target_id: 'ds1', column: 'region', value_source: { attr: 'region' }, op: 'in' }),
    ]);
  });

  it('shows the refusal of a view-as preview', async () => {
    m.preview.mockResolvedValue({ protected: true, enforced: true, allowed: false, code: 'rls_attribute_missing', clauses: [] });
    wrap(<RowSecurityCard wsId="ws1" />);
    const user = userEvent.setup();
    await screen.findByText(/No rules yet/);
    const selects = screen.getAllByRole('combobox');
    const member = selects.find((s) => s.id.endsWith('-vm'))!;
    const src = selects.find((s) => s.id.endsWith('-vd'))!;
    await waitFor(() => expect(member.querySelectorAll('option').length).toBeGreaterThan(1));
    await user.selectOptions(member, 'u1');
    await user.selectOptions(src, 'ds1');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/no value for the attribute/i)).toBeInTheDocument();
    expect(m.preview).toHaveBeenCalledWith('ws1', { data_source_id: 'ds1', user_id: 'u1' });
  });

  it('says when a member is never filtered instead of showing filtered rows', async () => {
    m.attributes.mockResolvedValue([{ user_id: 'u2', email: 'ed@example.com', role: 'member', attributes: {} }]);
    m.preview.mockResolvedValue({ protected: true, enforced: false, allowed: true, code: null, clauses: [], visible_rows: 4 });
    wrap(<RowSecurityCard wsId="ws1" />);
    const user = userEvent.setup();
    const pick = (end: string) => screen.getAllByRole('combobox').find((s) => s.id.endsWith(end))!;
    await waitFor(() => expect(pick('-vm').querySelectorAll('option').length).toBeGreaterThan(1));
    await user.selectOptions(pick('-vm'), 'u2');
    await user.selectOptions(pick('-vd'), 'ds1');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/they see all 4 rows/)).toBeInTheDocument();
  });

  it('warns about rules for roles that are never filtered', async () => {
    const rule = { target_id: 'ds1', column: 'region', op: 'in', enabled: true, value_source: { attr: 'region' } };
    m.policies.mockResolvedValue([
      { ...rule, id: 'p1', name: 'Members', subjects: [{ type: 'role', id: 'member' }] },
      { ...rule, id: 'p2', name: 'Readers', subjects: [{ type: 'role', id: 'viewer' }] },
    ]);
    wrap(<RowSecurityCard wsId="ws1" />);
    await screen.findByText('Members');
    expect(screen.getAllByText('Filters nobody')).toHaveLength(1);
    const user = userEvent.setup();
    expect(screen.queryByText(/Rules do not apply to/)).not.toBeInTheDocument();
    const ids = screen.getByLabelText('Names or ids');
    await user.clear(ids);
    await user.type(ids, 'viewer, admin');
    expect(screen.getByText(/Rules do not apply to: admin/)).toBeInTheDocument();
  });

  it('saves member attributes', async () => {
    m.setAttributes.mockResolvedValue({ user_id: 'u1', attributes: {} });
    wrap(<RowSecurityCard wsId="ws1" />);
    const user = userEvent.setup();
    await screen.findByText(/No rules yet/);
    const member = screen.getAllByRole('combobox').find((s) => s.id.endsWith('-mem'))!;
    await waitFor(() => expect(member.querySelectorAll('option').length).toBeGreaterThan(1));
    await user.selectOptions(member, 'u1');
    expect(screen.getByLabelText('Attributes', { selector: 'textarea' })).toHaveValue('region=north');
    await user.click(screen.getByRole('button', { name: 'Save attributes' }));
    await waitFor(() => expect(m.setAttributes).toHaveBeenCalledWith('ws1', 'u1', { region: ['north'] }));
  });
});

describe('EmbedTokensCard', () => {
  it('creates a token and shows it once with the frame header', async () => {
    m.createEmbedToken.mockResolvedValue({
      id: 't1', token: 'v1.abc.def', frame_ancestors: 'frame-ancestors https://app.example.com',
      status: 'active', origins: ['https://app.example.com'], expires_at: '2030-01-01T00:00:00Z',
      label: null, object_id: 'ds1', kind: 'data_source', attribute_keys: [], created_at: '', created_by: null, revoked_at: null,
    });
    wrap(<EmbedTokensCard wsId="ws1" />);
    const user = userEvent.setup();
    await screen.findByText('No tokens yet.');
    const create = screen.getByRole('button', { name: 'Create token' });
    expect(create).toBeDisabled();
    await waitFor(() => expect(screen.getByRole('option', { name: 'Sales' })).toBeInTheDocument());
    await user.selectOptions(screen.getByLabelText('Data source or id'), 'ds1');
    await user.type(screen.getByLabelText('Allowed sites'), 'https://app.example.com');
    await user.type(screen.getByLabelText('Viewer attributes'), 'region=north');
    await user.click(create);
    expect(await screen.findByText('v1.abc.def')).toBeInTheDocument();
    expect(screen.getByText('frame-ancestors https://app.example.com')).toBeInTheDocument();
    expect(m.createEmbedToken).toHaveBeenCalledWith(
      'ws1',
      expect.objectContaining({
        kind: 'data_source', object_id: 'ds1', origins: ['https://app.example.com'],
        attrs: { region: ['north'] }, ttl_seconds: 3600,
      }),
    );
  });

  it('revokes an active token after confirming', async () => {
    m.embedTokens.mockResolvedValue([
      { id: 't1', kind: 'data_source', object_id: 'ds1', label: 'Portal', origins: ['https://a.test'], attribute_keys: [], created_at: '', created_by: 'u', expires_at: '2030-01-01T00:00:00Z', revoked_at: null, status: 'active' },
      { id: 't2', kind: 'data_source', object_id: 'ds1', label: 'Old', origins: ['https://a.test'], attribute_keys: [], created_at: '', created_by: 'u', expires_at: '2020-01-01T00:00:00Z', revoked_at: null, status: 'expired' },
    ]);
    m.revokeEmbedToken.mockResolvedValue(undefined);
    wrap(<EmbedTokensCard wsId="ws1" />);
    const user = userEvent.setup();
    await screen.findByText('Portal');
    expect(screen.getAllByRole('button', { name: 'Revoke' })).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: 'Revoke' }));
    await user.click(await screen.findByRole('button', { name: 'Revoke token' }));
    await waitFor(() => expect(m.revokeEmbedToken).toHaveBeenCalledWith('ws1', 't1'));
  });
});
