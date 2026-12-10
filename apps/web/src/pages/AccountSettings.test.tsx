import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AccountSettings } from './AccountSettings';
import { useAuthStore } from '@/state/auth';

const updateProfile = vi.fn();
const changePassword = vi.fn();
const exportData = vi.fn();
const deleteAccount = vi.fn();
const getNotificationPrefs = vi.fn();
const setNotificationPrefs = vi.fn();
const navigateMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  authApi: {
    updateProfile: (b: unknown) => updateProfile(b),
    changePassword: (b: unknown) => changePassword(b),
    exportData: () => exportData(),
    deleteAccount: (e: string) => deleteAccount(e),
    getNotificationPrefs: () => getNotificationPrefs(),
    setNotificationPrefs: (b: unknown) => setNotificationPrefs(b),
  },
}));
vi.mock('react-router-dom', async (orig) => ({
  ...(await orig<typeof import('react-router-dom')>()),
  useNavigate: () => navigateMock,
}));

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <AccountSettings />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const origCreate = URL.createObjectURL;
const origRevoke = URL.revokeObjectURL;

describe('<AccountSettings>', () => {
  afterEach(() => {
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
  });

  beforeEach(() => {
    vi.clearAllMocks();
    getNotificationPrefs.mockResolvedValue({
      run_finished: false,
      run_failed: true,
      drift_alert: false,
      email_enabled: true,
    });
    useAuthStore.setState({
      refreshToken: 'rt-1',
      user: {
        id: 'u1',
        email: 'ada@example.com',
        display_name: 'Ada',
        is_active: true,
        is_superuser: false,
        created_at: '2026-01-01T00:00:00Z',
      },
    });
  });

  it('saves the display name and keeps email read-only', async () => {
    updateProfile.mockResolvedValue({ ...useAuthStore.getState().user, display_name: 'Ada L.' });
    const user = userEvent.setup();
    render(wrap());
    expect(screen.getByLabelText('Email')).toHaveAttribute('readonly');
    const name = screen.getByLabelText('Display name');
    await user.clear(name);
    await user.type(name, 'Ada L.');
    await user.click(screen.getByRole('button', { name: /save profile/i }));
    await waitFor(() => expect(updateProfile).toHaveBeenCalledWith({ display_name: 'Ada L.' }));
    expect(await screen.findByText('Saved.')).toBeInTheDocument();
  });

  it('changes the password sending the current refresh token', async () => {
    changePassword.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(wrap());
    await user.type(screen.getByLabelText('Current password'), 'old-password-1');
    await user.type(screen.getByLabelText(/^New password/), 'brand-new-password');
    await user.type(screen.getByLabelText('Confirm new password'), 'brand-new-password');
    await user.click(screen.getByRole('button', { name: /change password/i }));
    await waitFor(() =>
      expect(changePassword).toHaveBeenCalledWith({
        current_password: 'old-password-1',
        new_password: 'brand-new-password',
        refresh_token: 'rt-1',
      }),
    );
  });

  it('blocks a password over 72 bytes (not characters) with a localized message', async () => {
    const user = userEvent.setup();
    render(wrap());
    const pw = 'é'.repeat(40); // 40 characters, 80 bytes
    await user.type(screen.getByLabelText(/^New password/), pw);
    await user.type(screen.getByLabelText('Confirm new password'), pw);
    expect(screen.getByRole('alert')).toHaveTextContent(/at most 72 bytes/i);
    expect(screen.getByRole('button', { name: /change password/i })).toBeDisabled();
  });

  it('has a show/hide toggle on the password fields', async () => {
    const user = userEvent.setup();
    render(wrap());
    expect(screen.getByLabelText('Current password')).toHaveAttribute('type', 'password');
    await user.click(screen.getAllByRole('button', { name: /show password/i })[0]);
    expect(screen.getByLabelText('Current password')).toHaveAttribute('type', 'text');
    expect(screen.getByLabelText(/^New password/)).toHaveAttribute('type', 'text');
  });

  it('blocks mismatched confirmation', async () => {
    const user = userEvent.setup();
    render(wrap());
    await user.type(screen.getByLabelText(/^New password/), 'brand-new-password');
    await user.type(screen.getByLabelText('Confirm new password'), 'different-one');
    expect(screen.getByText('Passwords do not match.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /change password/i })).toBeDisabled();
  });

  it('delete requires typing the email, then signs out', async () => {
    deleteAccount.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(wrap());
    await user.click(screen.getByRole('button', { name: /delete my account/i }));
    const confirm = screen.getByRole('button', { name: 'Delete account' });
    expect(confirm).toBeDisabled();
    await user.type(screen.getByLabelText(/type ada@example.com/i), 'ada@example.com');
    expect(confirm).toBeEnabled();
    await user.click(confirm);
    await waitFor(() => expect(deleteAccount).toHaveBeenCalledWith('ada@example.com'));
    await waitFor(() => expect(navigateMock).toHaveBeenCalledWith('/login', { replace: true }));
    expect(useAuthStore.getState().user).toBeNull();
  });

  it('shows the server refusal inside the dialog', async () => {
    deleteAccount.mockRejectedValue(new Error('You are the only admin of Team'));
    const user = userEvent.setup();
    render(wrap());
    await user.click(screen.getByRole('button', { name: /delete my account/i }));
    await user.type(screen.getByLabelText(/type ada@example.com/i), 'ada@example.com');
    await user.click(screen.getByRole('button', { name: 'Delete account' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/only admin of Team/);
    expect(navigateMock).not.toHaveBeenCalled();
  });

  it('downloads the export', async () => {
    exportData.mockResolvedValue(new Blob(['{}']));
    const create = vi.fn(() => 'blob:x');
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const user = userEvent.setup();
    render(wrap());
    await user.click(screen.getByRole('button', { name: /download my data/i }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(revoke).toHaveBeenCalledWith('blob:x');
    click.mockRestore();
  });
});

describe('<AccountSettings> notifications', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getNotificationPrefs.mockResolvedValue({
      run_finished: false,
      run_failed: true,
      drift_alert: false,
      email_enabled: true,
    });
    useAuthStore.setState({
      user: {
        id: 'u1',
        email: 'ada@example.com',
        display_name: 'Ada',
        is_active: true,
        is_superuser: false,
        created_at: '2026-01-01T00:00:00Z',
      },
    } as never);
  });

  it('shows saved preferences and saves a toggle', async () => {
    setNotificationPrefs.mockResolvedValue({
      run_finished: true,
      run_failed: true,
      drift_alert: false,
      email_enabled: true,
    });
    const user = userEvent.setup();
    render(wrap());
    const finished = await screen.findByRole('switch', { name: 'Run finished' });
    expect(screen.getByRole('switch', { name: 'Run failed' })).toBeChecked();
    expect(finished).not.toBeChecked();
    await user.click(finished);
    await waitFor(() =>
      expect(setNotificationPrefs).toHaveBeenCalledWith({
        run_finished: true,
        run_failed: true,
        drift_alert: false,
      }),
    );
    await waitFor(() => expect(finished).toBeChecked());
  });

  it('warns when the server has no email', async () => {
    getNotificationPrefs.mockResolvedValue({
      run_finished: false,
      run_failed: true,
      drift_alert: false,
      email_enabled: false,
    });
    render(wrap());
    expect(await screen.findByText(/email is not set up on this server/i)).toBeInTheDocument();
    for (const name of ['Run finished', 'Run failed', 'Drift alert', 'Budget alert']) {
      expect(screen.getByRole('switch', { name })).toBeDisabled();
    }
  });

  it('budget alert emails are on unless switched off, and the switch is saved', async () => {
    setNotificationPrefs.mockResolvedValue({
      run_finished: false,
      run_failed: true,
      drift_alert: false,
      cost_alert: false,
      email_enabled: true,
    });
    const user = userEvent.setup();
    render(wrap());
    const sw = await screen.findByRole('switch', { name: 'Budget alert' });
    expect(sw).toBeChecked(); // older servers send no value: on
    await user.click(sw);
    await waitFor(() =>
      expect(setNotificationPrefs).toHaveBeenCalledWith({
        run_finished: false,
        run_failed: true,
        drift_alert: false,
        cost_alert: false,
      }),
    );
    await waitFor(() => expect(sw).not.toBeChecked());
  });
});
