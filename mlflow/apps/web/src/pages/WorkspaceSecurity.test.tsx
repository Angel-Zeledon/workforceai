import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const m = vi.hoisted(() => ({
  get: vi.fn(),
  save: vi.fn(),
  remove: vi.fn(),
  test: vi.fn(),
  download: vi.fn(),
  getRetention: vi.fn(),
  setRetention: vi.fn(),
  keys: vi.fn(),
  revoke: vi.fn(),
  saveBlob: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  ssoApi: { get: m.get, save: m.save, remove: m.remove, test: m.test },
  auditExportApi: { download: m.download, getRetention: m.getRetention, setRetention: m.setRetention },
  workspaceKeysApi: { list: m.keys, revoke: m.revoke },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
}));
vi.mock('@/api/rowSecurity', async (orig) => ({
  ...(await orig<typeof import('@/api/rowSecurity')>()),
  rowSecurityApi: {
    policies: vi.fn().mockResolvedValue([]),
    attributes: vi.fn().mockResolvedValue([]),
    embedTokens: vi.fn().mockResolvedValue([]),
  },
}));
vi.mock('@/api/downloads', () => ({ saveBlob: m.saveBlob }));

import { WorkspaceSecurity } from './WorkspaceSecurity';
import { parseDomains } from './workspaceSecurityDomains';

const EMPTY = {
  configured: false,
  enabled: false,
  issuer: null,
  client_id: null,
  client_secret_set: false,
  allowed_domains: [],
  default_role: 'member',
  enforce_sso: false,
  redirect_uri: 'https://app.test/api/v1/auth/sso/callback',
  available: true,
};

function renderIt() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/security']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/security" element={<WorkspaceSecurity />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(EMPTY);
  m.getRetention.mockResolvedValue({ days: null });
  m.keys.mockResolvedValue([]);
});

describe('parseDomains', () => {
  it('splits, lower-cases and strips @', () => {
    expect(parseDomains('Acme.com, @acme.es;  other.org\nacme.com')).toEqual([
      'acme.com',
      'acme.es',
      'other.org',
      'acme.com',
    ]);
  });
});

describe('WorkspaceSecurity', () => {
  it('shows the redirect address and saves a new provider with the secret', async () => {
    m.save.mockResolvedValue({ ...EMPTY, configured: true, enabled: true, client_secret_set: true });
    renderIt();
    expect(await screen.findByText('https://app.test/api/v1/auth/sso/callback')).toBeInTheDocument();
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Issuer URL'), 'https://idp.test/realm');
    await userEvent.type(screen.getByLabelText('Client ID'), 'cid');
    await userEvent.type(screen.getByLabelText('Client secret'), 'sh');
    await userEvent.type(screen.getByLabelText('Allowed email domains'), 'Acme.com, acme.es');
    await userEvent.selectOptions(screen.getByLabelText('Default role for new members'), 'viewer');
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() =>
      expect(m.save).toHaveBeenCalledWith('ws-1', {
        issuer: 'https://idp.test/realm',
        client_id: 'cid',
        client_secret: 'sh',
        allowed_domains: ['acme.com', 'acme.es'],
        default_role: 'viewer',
        enabled: true,
        enforce_sso: false,
      }),
    );
    expect(await screen.findByText('Saved.')).toBeInTheDocument();
  });

  it('keeps a stored secret (empty field) and never displays it', async () => {
    m.get.mockResolvedValue({
      ...EMPTY,
      configured: true,
      enabled: true,
      issuer: 'https://idp.test/realm',
      client_id: 'cid',
      client_secret_set: true,
      allowed_domains: ['acme.com'],
      default_role: 'viewer',
    });
    m.save.mockResolvedValue(EMPTY);
    renderIt();
    expect(await screen.findByDisplayValue('https://idp.test/realm')).toBeInTheDocument();
    expect(screen.getByText('A secret is saved. Leave empty to keep it.')).toBeInTheDocument();
    expect((screen.getByLabelText('Client secret') as HTMLInputElement).value).toBe('');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(m.save).toHaveBeenCalled());
    expect(m.save.mock.calls[0][1].client_secret).toBeUndefined();
  });

  it('turning single sign-on off disables and clears the enforce switch', async () => {
    m.get.mockResolvedValue({
      ...EMPTY,
      configured: true,
      enabled: true,
      issuer: 'https://idp.test/realm',
      client_id: 'cid',
      client_secret_set: true,
      allowed_domains: ['acme.com'],
      enforce_sso: true,
    });
    renderIt();
    const enforce = await screen.findByRole('switch', { name: 'Require single sign-on' });
    await waitFor(() => expect(enforce).toHaveAttribute('aria-checked', 'true'));
    await userEvent.click(screen.getByRole('switch', { name: 'Single sign-on is on' }));
    expect(enforce).toBeDisabled();
    expect(enforce).toHaveAttribute('aria-checked', 'false');
  });

  it('shows the server refusal in plain words', async () => {
    m.save.mockRejectedValue({
      isAxiosError: true,
      response: { status: 409, data: { detail: 'x', code: 'sso_domain_taken', params: { domain: 'acme.com' } } },
    });
    renderIt();
    await screen.findByText('https://app.test/api/v1/auth/sso/callback');
    await userEvent.type(screen.getByLabelText('Issuer URL'), 'https://idp.test/realm');
    await userEvent.type(screen.getByLabelText('Client ID'), 'cid');
    await userEvent.type(screen.getByLabelText('Client secret'), 'sh');
    await userEvent.type(screen.getByLabelText('Allowed email domains'), 'acme.com');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "The domain acme.com already belongs to another workspace's sign-in.",
    );
  });

  it('exports the audit log with the chosen filters and reports a truncated file', async () => {
    m.download.mockResolvedValue({ blob: new Blob(['x']), rows: 100000, truncated: true });
    renderIt();
    await screen.findByRole('button', { name: 'Export' });
    await userEvent.selectOptions(screen.getByLabelText('Format'), 'jsonl');
    await userEvent.type(screen.getByLabelText('Action'), 'api_key.create');
    await userEvent.click(screen.getByRole('button', { name: 'Export' }));
    await waitFor(() => expect(m.download).toHaveBeenCalled());
    const [ws, params] = m.download.mock.calls[0];
    expect(ws).toBe('ws-1');
    expect(params).toMatchObject({ format: 'jsonl', action: 'api_key.create' });
    await waitFor(() => expect(m.saveBlob).toHaveBeenCalledWith(expect.any(Blob), 'audit-log.jsonl'));
    expect(await screen.findByText(/reached its limit/)).toBeInTheDocument();
  });

  it('validates and saves the retention window', async () => {
    m.setRetention.mockResolvedValue({ days: 90 });
    renderIt();
    const field = await screen.findByLabelText('Keep the record for (days)');
    const save = screen.getByRole('button', { name: 'Save retention' });
    await userEvent.type(field, '7');
    expect(save).toBeDisabled();
    await userEvent.clear(field);
    await userEvent.type(field, '90');
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(m.setRetention).toHaveBeenCalledWith('ws-1', 90));
  });

  it('lists workspace keys and revokes one after confirming', async () => {
    m.keys.mockResolvedValue([
      {
        id: 'k1',
        name: 'ci',
        prefix: 'pck_abcd1234',
        workspace_id: 'ws-1',
        scopes: ['read'],
        expires_at: null,
        last_used_at: null,
        revoked_at: null,
        created_at: '2026-12-01T00:00:00Z',
        owner_id: 'u1',
        owner_email: 'ada@acme.test',
      },
      {
        id: 'k2',
        name: 'old',
        prefix: 'pck_zzzz0000',
        workspace_id: 'ws-1',
        scopes: ['read'],
        expires_at: null,
        last_used_at: null,
        revoked_at: '2026-12-02T00:00:00Z',
        created_at: '2026-12-01T00:00:00Z',
        owner_id: 'u1',
        owner_email: 'ada@acme.test',
      },
    ]);
    m.revoke.mockResolvedValue(undefined);
    renderIt();
    expect(await screen.findByText('pck_abcd1234')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Revoke' })).toHaveLength(1); // the revoked key has none
    await userEvent.click(screen.getByRole('button', { name: 'Revoke' }));
    const confirm = await screen.findAllByRole('button', { name: 'Revoke' });
    await userEvent.click(confirm[confirm.length - 1]);
    await waitFor(() => expect(m.revoke).toHaveBeenCalledWith('ws-1', 'k1'));
  });
});
