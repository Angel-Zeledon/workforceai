import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { MfaStatus } from '@/api/types';
import { i18n } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { TwoFactorPanel } from './TwoFactorPanel';
import { groupSecret } from './twoFactor.helpers';

const m = vi.hoisted(() => ({
  status: vi.fn(),
  totpSetup: vi.fn(),
  totpConfirm: vi.fn(),
  removeFactor: vi.fn(),
  regenerateRecoveryCodes: vi.fn(),
  webauthnRegisterOptions: vi.fn(),
  webauthnRegisterVerify: vi.fn(),
  saveBlob: vi.fn(),
  supported: vi.fn(() => false),
  createCredential: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  mfaApi: {
    status: () => m.status(),
    totpSetup: (pw?: string) => m.totpSetup(pw),
    totpConfirm: (code: string, name?: string) => m.totpConfirm(code, name),
    removeFactor: (id: string, pw?: string) => m.removeFactor(id, pw),
    regenerateRecoveryCodes: (pw?: string) => m.regenerateRecoveryCodes(pw),
    webauthnRegisterOptions: (pw?: string, passkey?: boolean) => m.webauthnRegisterOptions(pw, passkey),
    webauthnRegisterVerify: (b: unknown) => m.webauthnRegisterVerify(b),
  },
}));
vi.mock('@/api/downloads', () => ({ saveBlob: m.saveBlob }));
vi.mock('@/lib/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/webauthn')>()),
  webauthnSupported: () => m.supported(),
  createCredential: (o: unknown) => m.createCredential(o),
}));

const OFF: MfaStatus = {
  enabled: false,
  methods: [],
  factors: [],
  recovery_codes_left: 0,
  webauthn_available: false,
  required_by: [],
};
const APP = {
  id: 'f1',
  kind: 'totp' as const,
  name: 'Phone',
  created_at: '2026-11-01T10:00:00Z',
  last_used_at: null,
};
const ON: MfaStatus = { ...OFF, enabled: true, methods: ['totp', 'recovery'], factors: [APP], recovery_codes_left: 10 };

function apiError(status: number, code: string) {
  return Object.assign(new Error(code), { response: { status, data: { detail: code, code, params: {} } } });
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <TwoFactorPanel />
    </QueryClientProvider>,
  );
}

const SETUP = {
  factor_id: 'f9',
  secret: 'JBSWY3DPEHPK3PXP',
  otpauth_uri: 'otpauth://totp/mymlflow:ada%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=mymlflow',
};

beforeEach(() => {
  vi.clearAllMocks();
  m.status.mockResolvedValue(OFF);
  m.supported.mockReturnValue(false);
});

describe('<TwoFactorPanel>', () => {
  it('groups the secret in fours', () => {
    expect(groupSecret('JBSWY3DPEHPK3PXP')).toBe('JBSW Y3DP EHPK 3PXP');
    expect(groupSecret('ABCDE')).toBe('ABCD E');
  });

  it('sets up an authenticator app: QR, manual key, code, recovery codes shown once', async () => {
    m.totpSetup.mockResolvedValue(SETUP);
    m.totpConfirm.mockResolvedValue({ factor: APP, recovery_codes: ['aaaa-bbbb', 'cccc-dddd'] });
    const user = userEvent.setup();
    mount();
    expect(await screen.findByText('Two-step verification is off.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Set up authenticator app' }));
    expect(m.totpSetup).toHaveBeenCalledWith(undefined);
    const dialog = await screen.findByRole('dialog', { name: 'Set up an authenticator app' });
    expect(within(dialog).getByRole('img', { name: 'QR code for your authenticator app' })).toBeInTheDocument();
    expect(within(dialog).queryByText('JBSW Y3DP EHPK 3PXP')).toBeNull();
    await user.click(within(dialog).getByRole('button', { name: /enter the key by hand/i }));
    expect(within(dialog).getByText('JBSW Y3DP EHPK 3PXP')).toBeInTheDocument();
    const turnOn = within(dialog).getByRole('button', { name: 'Turn on' });
    expect(turnOn).toBeDisabled();
    await user.type(within(dialog).getByLabelText(/6-digit code/), '123456');
    m.status.mockResolvedValue(ON);
    await user.click(turnOn);
    expect(m.totpConfirm).toHaveBeenCalledWith('123456', undefined);
    const codes = await screen.findByRole('dialog', { name: 'Save your recovery codes' });
    expect(within(codes).getByText('aaaa-bbbb')).toBeInTheDocument();
    await user.click(within(codes).getByRole('button', { name: 'Download' }));
    expect(m.saveBlob).toHaveBeenCalledWith(expect.any(Blob), 'recovery-codes.txt');
    await user.click(within(codes).getByRole('button', { name: 'I saved them' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(await screen.findByText('Two-step verification is on.')).toBeInTheDocument();
  });

  it('asks for the password when the API wants it, then retries with it', async () => {
    m.totpSetup.mockRejectedValueOnce(apiError(403, 'password_confirmation_required')).mockResolvedValueOnce(SETUP);
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Set up authenticator app' }));
    const dialog = await screen.findByRole('dialog', { name: 'Confirm your password' });
    await user.type(within(dialog).getByLabelText('Current password'), 'hunter22');
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));
    await waitFor(() => expect(m.totpSetup).toHaveBeenLastCalledWith('hunter22'));
    expect(await screen.findByRole('dialog', { name: 'Set up an authenticator app' })).toBeInTheDocument();
  });

  it('keeps the password dialog open with the error when the password is wrong', async () => {
    m.totpSetup.mockRejectedValue(apiError(403, 'password_confirmation_required'));
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Set up authenticator app' }));
    const dialog = await screen.findByRole('dialog', { name: 'Confirm your password' });
    await user.type(within(dialog).getByLabelText('Current password'), 'wrong');
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });

  it('lists factors and removes one after confirming', async () => {
    m.status.mockResolvedValue(ON);
    m.removeFactor.mockResolvedValue(OFF);
    const user = userEvent.setup();
    mount();
    expect(await screen.findByText('Phone')).toBeInTheDocument();
    expect(screen.getByText(/never used/)).toBeInTheDocument();
    expect(screen.getByText('10 codes left.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Set up authenticator app' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Remove Phone' }));
    const dialog = await screen.findByRole('dialog', { name: 'Remove Phone?' });
    expect(dialog).toHaveTextContent(/last second factor/);
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(m.removeFactor).toHaveBeenCalledWith('f1', undefined));
    expect(await screen.findByText('Phone was removed.')).toBeInTheDocument();
    expect(screen.getByText('Two-step verification is off.')).toBeInTheDocument();
  });

  it('regenerates recovery codes', async () => {
    m.status.mockResolvedValue(ON);
    m.regenerateRecoveryCodes.mockResolvedValue({ recovery_codes: ['eeee-ffff'] });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Create new codes' }));
    const confirm = await screen.findByRole('dialog', { name: 'Create new recovery codes?' });
    await user.click(within(confirm).getByRole('button', { name: 'Create new codes' }));
    const codes = await screen.findByRole('dialog', { name: 'Save your recovery codes' });
    expect(within(codes).getByText('eeee-ffff')).toBeInTheDocument();
  });

  it('warns about the workspaces that require two-step verification', async () => {
    m.status.mockResolvedValue({ ...OFF, required_by: ['Acme', 'Beta'] });
    mount();
    expect(await screen.findByRole('alert')).toHaveTextContent('Acme, Beta');
  });

  it('hides the security key button when the server or the browser cannot use keys', async () => {
    m.status.mockResolvedValue({ ...OFF, webauthn_available: true });
    mount();
    await screen.findByText('Two-step verification is off.');
    expect(screen.queryByRole('button', { name: 'Add security key' })).toBeNull();
  });

  it('adds a passkey: asks for a discoverable credential and badges it', async () => {
    m.supported.mockReturnValue(true);
    m.status.mockResolvedValue({ ...ON, webauthn_available: true });
    m.webauthnRegisterOptions.mockResolvedValue({ options: { challenge: 'AA' }, state: 'S1' });
    m.createCredential.mockResolvedValue({ id: 'c1' });
    m.webauthnRegisterVerify.mockResolvedValue({ recovery_codes: [] });
    const user = userEvent.setup();
    mount();
    expect(await screen.findByText(/signs you in without your password/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add passkey' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add a passkey' });
    await user.type(within(dialog).getByLabelText('Name'), 'Laptop');
    m.status.mockResolvedValue({
      ...ON,
      webauthn_available: true,
      factors: [APP, { id: 'f2', kind: 'webauthn', name: 'Laptop', passkey: true, created_at: APP.created_at, last_used_at: null }],
    });
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(m.webauthnRegisterOptions).toHaveBeenCalledWith(undefined, true));
    expect(m.webauthnRegisterVerify).toHaveBeenCalledWith({ state: 'S1', name: 'Laptop', credential: { id: 'c1' } });
    expect(await screen.findByText(/Passkey added\./)).toBeInTheDocument();
    const list = await screen.findByRole('list', { name: 'Your second factors' });
    await waitFor(() => expect(within(list).getAllByText('Passkey').length).toBeGreaterThan(0));
  });

  it('adds a plain security key without the passkey flag', async () => {
    m.supported.mockReturnValue(true);
    m.status.mockResolvedValue({ ...ON, webauthn_available: true });
    m.webauthnRegisterOptions.mockResolvedValue({ options: { challenge: 'AA' }, state: 'S1' });
    m.createCredential.mockResolvedValue({ id: 'c1' });
    m.webauthnRegisterVerify.mockResolvedValue({ recovery_codes: [] });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Add security key' }));
    const dialog = await screen.findByRole('dialog', { name: 'Add a security key' });
    await user.click(within(dialog).getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(m.webauthnRegisterOptions).toHaveBeenCalledWith(undefined, false));
  });

  it('shows the loading error with a retry', async () => {
    m.status.mockRejectedValue(apiError(500, 'internal_error'));
    mount();
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });

  it('renders every visible string through the catalogue', async () => {
    m.status.mockResolvedValue({ ...ON, required_by: ['Acme'] });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderPseudo(
      <QueryClientProvider client={qc}>
        <TwoFactorPanel />
      </QueryClientProvider>,
    );
    expect(await screen.findByText(pseudo('Two-step verification is on.'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Phone', '·'] });
  });

  it('has a Spanish translation', async () => {
    m.status.mockResolvedValue(ON);
    await i18n.changeLanguage('es');
    mount();
    expect(await screen.findByText('La verificación en dos pasos está activada.')).toBeInTheDocument();
    expect(screen.getByText('Quedan 10 códigos.')).toBeInTheDocument();
  });
});
