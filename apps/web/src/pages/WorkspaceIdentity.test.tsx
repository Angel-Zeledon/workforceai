import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { PermissionCatalogue, SamlConfig } from '@/api/types';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { splitPems } from '@/components/workspace/identity/saml.helpers';
import { WorkspaceIdentity } from './WorkspaceIdentity';

const m = vi.hoisted(() => ({
  mine: vi.fn(),
  policy: vi.fn(),
  savePolicy: vi.fn(),
  mappings: vi.fn(),
  saveMappings: vi.fn(),
  catalogue: vi.fn(),
  saml: vi.fn(),
  sp: vi.fn(),
  saveSaml: vi.fn(),
  removeSaml: vi.fn(),
  parseMetadata: vi.fn(),
  scim: vi.fn(),
  createScim: vi.fn(),
  revokeScim: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspaceRolesApi: {
    myPermissions: (ws: string) => m.mine(ws),
    securityPolicy: (ws: string) => m.policy(ws),
    saveSecurityPolicy: (ws: string, b: unknown) => m.savePolicy(ws, b),
    groupMappings: (ws: string) => m.mappings(ws),
    saveGroupMappings: (ws: string, b: unknown) => m.saveMappings(ws, b),
    catalogue: (ws: string) => m.catalogue(ws),
  },
  samlApi: {
    get: (ws: string) => m.saml(ws),
    serviceProvider: (ws: string) => m.sp(ws),
    save: (ws: string, b: unknown) => m.saveSaml(ws, b),
    remove: (ws: string) => m.removeSaml(ws),
    parseMetadata: (ws: string, b: unknown) => m.parseMetadata(ws, b),
  },
  scimApi: {
    list: (ws: string) => m.scim(ws),
    create: (ws: string, name: string) => m.createScim(ws, name),
    revoke: (ws: string, id: string) => m.revokeScim(ws, id),
  },
}));

const POLICY = { require_mfa: false, sso_satisfies_mfa: true, group_role_sync: false };
const CATALOGUE: PermissionCatalogue = {
  permissions: [{ key: 'workspace.read', tier: 'read' }],
  roles: [
    { role: 'owner', permissions: ['workspace.read'], assignable: false },
    { role: 'member', permissions: ['workspace.read'], assignable: true },
    { role: 'viewer', permissions: ['workspace.read'], assignable: true },
  ],
  custom_roles: [
    { id: 'cr1', name: 'Auditors', description: null, base_role: 'viewer', permissions: ['workspace.read'], member_count: 0 },
  ],
};
const PEM = '-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----';
const SAML: SamlConfig = {
  enabled: true,
  idp_entity_id: 'https://idp.acme.test/entity',
  idp_sso_url: 'https://idp.acme.test/sso',
  idp_certs: [{ fingerprint_sha256: 'AA:BB', subject: 'CN=idp', not_after: '2030-01-01T00:00:00Z' }],
  idp_slo_url: null,
  sign_requests: true,
  allowed_domains: ['acme.test'],
  default_role: 'member',
  enforce_sso: false,
  allow_idp_initiated: false,
  email_attribute: null,
  name_attribute: null,
  groups_attribute: null,
  sp_entity_id: 'https://app.test/api/v1/auth/saml/ws-1/metadata',
  acs_url: 'https://app.test/api/v1/auth/saml/ws-1/acs',
  metadata_url: 'https://app.test/api/v1/auth/saml/ws-1/metadata',
  login_url: 'https://app.test/api/v1/auth/saml/ws-1/login',
  slo_url: 'https://app.test/api/v1/auth/saml/ws-1/slo',
  sp_cert_pem: null,
};

const SP = {
  sp_entity_id: SAML.sp_entity_id,
  acs_url: SAML.acs_url,
  metadata_url: SAML.metadata_url,
  login_url: SAML.login_url,
  slo_url: SAML.slo_url,
};

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={['/workspaces/ws-1/settings/identity']}>
          <Routes>
            <Route path="/workspaces/:wsId/settings/:settingsTab" element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

function apiError(status: number, code: string) {
  return Object.assign(new Error(code), { response: { status, data: { detail: code, code, params: {} } } });
}

function card(title: string): HTMLElement {
  return screen.getByText(title, { selector: 'header span' }).closest('section')!;
}

beforeEach(() => {
  vi.clearAllMocks();
  m.mine.mockResolvedValue({ role: 'admin', custom_role_id: null, permissions: ['workspace.read', 'settings.manage', 'member.manage'] });
  m.policy.mockResolvedValue(POLICY);
  m.mappings.mockResolvedValue({ mappings: [], group_role_sync: false });
  m.catalogue.mockResolvedValue(CATALOGUE);
  m.saml.mockResolvedValue(null);
  m.sp.mockResolvedValue(SP);
  m.scim.mockResolvedValue({ base_url: 'https://app.test/api/v1/scim/v2', tokens: [] });
});

describe('PEM splitting', () => {
  it('splits several certificates and keeps a bare body', () => {
    expect(splitPems('')).toEqual([]);
    expect(splitPems(`${PEM}\n\n${PEM}`)).toEqual([PEM, PEM]);
    expect(splitPems('  MIIBbase64  ')).toEqual(['MIIBbase64']);
  });
});

describe('<WorkspaceIdentity> sign-in policy', () => {
  it('saves the toggles', async () => {
    m.savePolicy.mockResolvedValue({ ...POLICY, group_role_sync: true });
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    const sync = await screen.findByRole('switch', { name: 'Identity provider groups set roles' });
    await user.click(sync);
    await user.click(within(card('Sign-in policy')).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(m.savePolicy).toHaveBeenCalledWith('ws-1', { ...POLICY, group_role_sync: true }));
  });

  it('explains that the admin needs two-step verification first, with a link to set it up', async () => {
    m.savePolicy.mockRejectedValue(apiError(409, 'mfa_policy_needs_your_mfa'));
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    await user.click(await screen.findByRole('switch', { name: 'Require two-step verification' }));
    await user.click(within(card('Sign-in policy')).getByRole('button', { name: 'Save' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Turn on two-step verification for yourself first');
    expect(within(alert).getByRole('link', { name: 'Set up two-step verification' })).toHaveAttribute(
      'href',
      '/account?tab=security',
    );
  });

  it('members only read the policy and see no admin cards', async () => {
    m.mine.mockResolvedValue({ role: 'member', custom_role_id: null, permissions: ['workspace.read'] });
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    expect(await screen.findByText(/managed by workspace owners and admins/)).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Require two-step verification' })).toBeDisabled();
    expect(screen.queryByText('SAML single sign-on')).toBeNull();
    expect(m.saml).not.toHaveBeenCalled();
    expect(m.scim).not.toHaveBeenCalled();
  });
});

describe('<WorkspaceIdentity> SAML', () => {
  it('imports IdP metadata into the form and saves it', async () => {
    m.parseMetadata.mockResolvedValue({
      idp_entity_id: 'https://idp.acme.test/entity',
      idp_sso_url: 'https://idp.acme.test/sso',
      idp_certs: [PEM],
      idp_slo_url: 'https://idp.acme.test/slo',
    });
    m.saveSaml.mockResolvedValue(SAML);
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    // The values for the identity provider are there before anything is saved.
    expect(await screen.findByText(SP.acs_url)).toBeInTheDocument();
    expect(m.sp).toHaveBeenCalledWith('ws-1');
    await user.type(screen.getByLabelText('Metadata URL'), 'https://idp.acme.test/metadata');
    await user.click(screen.getByRole('button', { name: 'Import metadata' }));
    await waitFor(() => expect(m.parseMetadata).toHaveBeenCalledWith('ws-1', { url: 'https://idp.acme.test/metadata' }));
    expect(screen.getByLabelText('Identity provider entity ID')).toHaveValue('https://idp.acme.test/entity');
    expect(screen.getByLabelText('Signing certificates')).toHaveValue(PEM);
    expect(screen.getByLabelText('Identity provider logout URL (optional)')).toHaveValue('https://idp.acme.test/slo');
    await user.type(within(card('SAML single sign-on')).getByLabelText('Allowed email domains'), 'acme.test');
    await user.click(within(card('SAML single sign-on')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.saveSaml).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({
          enabled: true,
          idp_entity_id: 'https://idp.acme.test/entity',
          idp_sso_url: 'https://idp.acme.test/sso',
          idp_certs: [PEM],
          allowed_domains: ['acme.test'],
          default_role: 'member',
          enforce_sso: false,
          allow_idp_initiated: false,
          idp_slo_url: 'https://idp.acme.test/slo',
          sign_requests: true,
        }),
      ),
    );
    expect(await screen.findByText(SAML.acs_url)).toBeInTheDocument();
  });

  it('keeps the saved certificates when the textarea is left empty, and removes SAML after confirming', async () => {
    m.saml.mockResolvedValue(SAML);
    m.saveSaml.mockResolvedValue(SAML);
    m.removeSaml.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    expect(await screen.findByText('CN=idp')).toBeInTheDocument();
    expect(screen.getByText(SAML.sp_entity_id === SAML.metadata_url ? SAML.acs_url : SAML.sp_entity_id)).toBeInTheDocument();
    await user.click(within(card('SAML single sign-on')).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(m.saveSaml).toHaveBeenCalled());
    expect(m.saveSaml.mock.calls[0]![1]).not.toHaveProperty('idp_certs');
    await user.click(screen.getByRole('button', { name: 'Remove SAML' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove SAML single sign-on?' });
    await user.click(within(dialog).getByRole('button', { name: 'Remove SAML' }));
    await waitFor(() => expect(m.removeSaml).toHaveBeenCalledWith('ws-1'));
    // The SP values stay, so the admin can configure a new identity provider.
    await waitFor(() => expect(screen.queryByText('CN=idp')).toBeNull());
    expect(screen.getByText(SP.acs_url)).toBeInTheDocument();
  });

  it('shows our logout URL, requires https for the IdP logout URL and saves the signing switch', async () => {
    m.saml.mockResolvedValue(SAML);
    m.saveSaml.mockResolvedValue(SAML);
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    expect(await screen.findByText(SAML.slo_url)).toBeInTheDocument();
    const saml = card('SAML single sign-on');
    const slo = within(saml).getByLabelText('Identity provider logout URL (optional)');
    await user.type(slo, 'http://idp.acme.test/slo');
    expect(within(saml).getByText('Use an https:// address.')).toBeInTheDocument();
    expect(within(saml).getByRole('button', { name: 'Save' })).toBeDisabled();
    await user.clear(slo);
    await user.type(slo, 'https://idp.acme.test/slo');
    await user.click(within(saml).getByRole('switch', { name: 'Sign requests' }));
    await user.click(within(saml).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.saveSaml).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({ idp_slo_url: 'https://idp.acme.test/slo', sign_requests: false }),
      ),
    );
  });

  it('explains when the SP values are unavailable (no public base URL)', async () => {
    m.sp.mockRejectedValue(apiError(409, 'sso_not_available'));
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    expect(await screen.findByText(/PYCARET_PUBLIC_BASE_URL/)).toBeInTheDocument();
    expect(screen.queryByText(SP.acs_url)).toBeNull();
  });

  it('shows a metadata error', async () => {
    m.parseMetadata.mockRejectedValue(apiError(422, 'saml_metadata_invalid'));
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    await user.type(await screen.findByLabelText('Metadata XML'), '<x/>');
    await user.click(screen.getByRole('button', { name: 'Import metadata' }));
    await waitFor(() => expect(m.parseMetadata).toHaveBeenCalledWith('ws-1', { xml: '<x/>' }));
    expect(await within(card('SAML single sign-on')).findByRole('alert')).toBeInTheDocument();
  });
});

describe('<WorkspaceIdentity> SCIM', () => {
  it('creates a token, shows it once, lists and revokes tokens', async () => {
    m.createScim.mockResolvedValue({
      id: 't1',
      name: 'Okta',
      prefix: 'scim_ab',
      created_at: '2026-12-01T00:00:00Z',
      last_used_at: null,
      revoked_at: null,
      token: 'scim_ab_SECRET',
    });
    m.revokeScim.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    expect(await screen.findByText('https://app.test/api/v1/scim/v2')).toBeInTheDocument();
    expect(screen.getByText('No tokens yet.')).toBeInTheDocument();
    m.scim.mockResolvedValue({
      base_url: 'https://app.test/api/v1/scim/v2',
      tokens: [{ id: 't1', name: 'Okta', prefix: 'scim_ab', created_at: '2026-12-01T00:00:00Z', last_used_at: null, revoked_at: null }],
    });
    await user.type(screen.getByLabelText(/Token name/), 'Okta');
    await user.click(screen.getByRole('button', { name: 'Create token' }));
    expect(await screen.findByText('scim_ab_SECRET')).toBeInTheDocument();
    expect(m.createScim).toHaveBeenCalledWith('ws-1', 'Okta');
    await user.click(screen.getByRole('button', { name: 'I copied it' }));
    expect(screen.queryByText('scim_ab_SECRET')).toBeNull();
    await user.click(await screen.findByRole('button', { name: 'Revoke Okta' }));
    const dialog = await screen.findByRole('dialog', { name: 'Revoke Okta?' });
    await user.click(within(dialog).getByRole('button', { name: 'Revoke' }));
    await waitFor(() => expect(m.revokeScim).toHaveBeenCalledWith('ws-1', 't1'));
  });
});

describe('<WorkspaceIdentity> group mappings', () => {
  it('adds a mapping to a custom role and saves the whole list', async () => {
    m.saveMappings.mockResolvedValue({ mappings: [{ group: 'auditors', custom_role_id: 'cr1' }], group_role_sync: false });
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    expect(await screen.findByText('No group mappings yet.')).toBeInTheDocument();
    expect(screen.getByText(/Mappings are saved but not applied/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add mapping' }));
    await user.type(screen.getByLabelText('Group'), 'auditors');
    await waitFor(() => expect(screen.getByRole('option', { name: 'Auditors' })).toBeInTheDocument());
    await user.selectOptions(screen.getByLabelText('Role'), 'custom:cr1');
    await user.click(within(card('Group mappings')).getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(m.saveMappings).toHaveBeenCalledWith('ws-1', [{ group: 'auditors', custom_role_id: 'cr1' }]),
    );
  });

  it('refuses a group listed twice', async () => {
    m.mappings.mockResolvedValue({ mappings: [{ group: 'Eng', role: 'member' }], group_role_sync: true });
    const user = userEvent.setup();
    render(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    await screen.findByDisplayValue('Eng');
    await user.click(screen.getByRole('button', { name: 'Add mapping' }));
    const inputs = screen.getAllByPlaceholderText(/Group name or ID/);
    await user.type(inputs[1]!, 'eng');
    expect(await screen.findByText('The group eng is listed twice.')).toBeInTheDocument();
    expect(within(card('Group mappings')).getByRole('button', { name: 'Save' })).toBeDisabled();
  });
});

describe('<WorkspaceIdentity> i18n', () => {
  it('renders every visible string through the catalogue', async () => {
    m.saml.mockResolvedValue(SAML);
    renderPseudo(<WorkspaceIdentity />, { wrapper: makeWrapper() });
    await screen.findByText(pseudo('Sign-in policy'));
    await screen.findByText('CN=idp');
    await screen.findByText(pseudo('No tokens yet.'));
    await screen.findByText(pseudo('No group mappings yet.'));
    expectNoRawLiterals(document.body, {
      allow: ['https://', '-----BEGIN CERTIFICATE-----', 'acme.test', 'https://idp.acme.test/entity', 'https://idp.acme.test/sso'],
    });
  });
});
