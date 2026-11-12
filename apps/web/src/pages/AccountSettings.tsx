/**
 * /account — profile, password, theme, API keys and the user's data rights
 * (export + account deletion).
 */

import { useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronRight, Download, Monitor, Moon, Sun, Trash2 } from 'lucide-react';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import { Switch } from '@/components/ui/Switch';
import type { NotificationPrefs } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { useAuthStore } from '@/state/auth';
import { useUIPrefs, type Theme } from '@/state/uiPrefs';
import { PageHeader } from '@/components/ui/PageHeader';

const inputClass =
  'w-full rounded-[9px] border border-ink-200 bg-white px-3 py-2 text-sm text-ink-900 ' +
  'dark:border-ink-700 dark:bg-ink-950 dark:text-ink-50 focus:outline-none focus:ring-2 focus:ring-accent-500';

const THEME_OPTIONS: { value: Theme; label: ReactNode; title: string; ariaLabel: string }[] = [
  { value: 'light', label: <Sun size={14} aria-hidden className="mx-auto" />, title: 'Light', ariaLabel: 'Light' },
  { value: 'dark', label: <Moon size={14} aria-hidden className="mx-auto" />, title: 'Dark', ariaLabel: 'Dark' },
  { value: 'system', label: <Monitor size={14} aria-hidden className="mx-auto" />, title: 'System', ariaLabel: 'System' },
];

function Field({ label, htmlFor, children }: { label: string; htmlFor: string; children: ReactNode }) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1 block text-xs font-medium text-ink-600 dark:text-ink-300">
        {label}
      </label>
      {children}
    </div>
  );
}

function ProfileCard() {
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);
  const [name, setName] = useState(user?.display_name ?? '');
  const save = useMutation({
    mutationFn: () => authApi.updateProfile({ display_name: name.trim() || null }),
    onSuccess: (u) => setUser(u),
  });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <Card header="Profile">
      <form onSubmit={onSubmit} className="max-w-md space-y-3">
        <Field label="Email" htmlFor="acct-email">
          <input id="acct-email" className={`${inputClass} opacity-70`} value={user?.email ?? ''} readOnly />
        </Field>
        <Field label="Display name" htmlFor="acct-name">
          <input
            id="acct-name"
            className={inputClass}
            value={name}
            maxLength={128}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <div className="flex items-center gap-3">
          <Button type="submit" variant="primary" disabled={save.isPending}>
            Save profile
          </Button>
          {save.isSuccess && <span role="status" className="text-xs text-ink-500">Saved.</span>}
          {save.isError && <span role="alert" className="text-xs text-red-600">{errorMessage(save.error)}</span>}
        </div>
      </form>
    </Card>
  );
}

function PasswordCard() {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const mismatch = confirm.length > 0 && next !== confirm;
  const change = useMutation({
    mutationFn: () =>
      authApi.changePassword({
        current_password: current,
        new_password: next,
        refresh_token: useAuthStore.getState().refreshToken,
      }),
    onSuccess: () => {
      setCurrent('');
      setNext('');
      setConfirm('');
    },
  });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!mismatch) change.mutate();
  };
  return (
    <Card header="Password">
      <form onSubmit={onSubmit} className="max-w-md space-y-3">
        <Field label="Current password" htmlFor="acct-cur">
          <input id="acct-cur" type="password" autoComplete="current-password" required className={inputClass}
            value={current} onChange={(e) => setCurrent(e.target.value)} />
        </Field>
        <Field label="New password (min. 10 characters)" htmlFor="acct-new">
          <input id="acct-new" type="password" autoComplete="new-password" required minLength={10} maxLength={72}
            className={inputClass} value={next} onChange={(e) => setNext(e.target.value)} />
        </Field>
        <Field label="Confirm new password" htmlFor="acct-confirm">
          <input id="acct-confirm" type="password" autoComplete="new-password" required className={inputClass}
            value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </Field>
        {mismatch && <p role="alert" className="text-xs text-red-600">Passwords do not match.</p>}
        <p className="text-xs text-ink-500">Changing your password signs you out of your other devices.</p>
        <div className="flex items-center gap-3">
          <Button type="submit" variant="primary" disabled={change.isPending || mismatch}>
            Change password
          </Button>
          {change.isSuccess && <span role="status" className="text-xs text-ink-500">Password changed.</span>}
          {change.isError && <span role="alert" className="text-xs text-red-600">{errorMessage(change.error)}</span>}
        </div>
      </form>
    </Card>
  );
}

function ThemeCard() {
  const theme = useUIPrefs((s) => s.theme);
  const setTheme = useUIPrefs((s) => s.setTheme);
  return (
    <Card header="Theme">
      <div className="max-w-xs">
        <SegmentedControl<Theme> aria-label="Theme" options={THEME_OPTIONS} value={theme} onChange={setTheme} />
      </div>
    </Card>
  );
}

const NOTIFICATION_ROWS: { key: keyof NotificationPrefs; label: string; hint: string }[] = [
  { key: 'run_failed', label: 'Run failed', hint: 'Email me when one of my runs fails.' },
  { key: 'run_finished', label: 'Run finished', hint: 'Email me when one of my runs completes successfully.' },
  { key: 'drift_alert', label: 'Drift alert', hint: 'Email me when a deployment I created drifts.' },
];

function NotificationsCard() {
  const qc = useQueryClient();
  const prefs = useQuery({ queryKey: ['auth', 'notifications'], queryFn: authApi.getNotificationPrefs });
  const save = useMutation({
    mutationFn: (next: NotificationPrefs) => authApi.setNotificationPrefs(next),
    onSuccess: (data) => qc.setQueryData(['auth', 'notifications'], data),
  });
  const current = save.data ?? prefs.data;
  const toggle = (key: keyof NotificationPrefs, value: boolean) => {
    if (!current) return;
    save.mutate({
      run_finished: current.run_finished,
      run_failed: current.run_failed,
      drift_alert: current.drift_alert,
      [key]: value,
    });
  };
  return (
    <Card header="Notifications">
      {prefs.isError && (
        <p role="alert" className="text-sm text-red-600">{errorMessage(prefs.error)}</p>
      )}
      {prefs.isLoading && <p className="text-sm text-ink-500">Loading...</p>}
      {current && (
        <div className="space-y-3">
          {!current.email_enabled && (
            <p className="text-sm text-ink-500">
              Email is not set up on this server, so these preferences have no effect yet.
            </p>
          )}
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">
            {NOTIFICATION_ROWS.map((row) => (
              <li key={row.key} className="flex items-center justify-between gap-4 py-3">
                <div>
                  <p className="text-sm font-medium text-ink-900 dark:text-ink-50">{row.label}</p>
                  <p className="text-xs text-ink-500">{row.hint}</p>
                </div>
                <Switch
                  aria-label={row.label}
                  checked={current[row.key]}
                  disabled={save.isPending}
                  onChange={(v) => toggle(row.key, v)}
                />
              </li>
            ))}
          </ul>
          {save.isError && (
            <p role="alert" className="text-xs text-red-600">{errorMessage(save.error)}</p>
          )}
        </div>
      )}
    </Card>
  );
}

function DataCard() {
  const user = useAuthStore((s) => s.user);
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState('');

  const download = useMutation({
    mutationFn: async () => {
      const blob = await authApi.exportData();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'pycaret-studio-export.json';
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    },
  });
  const del = useMutation({
    mutationFn: () => authApi.deleteAccount(email.trim()),
    onSuccess: () => {
      useAuthStore.getState().clear();
      navigate('/login', { replace: true });
    },
  });
  const matches = !!user && email.trim().toLowerCase() === user.email.toLowerCase();
  const close = () => {
    setOpen(false);
    setEmail('');
    del.reset();
  };

  return (
    <Card header="Your data">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="max-w-md text-sm text-ink-600 dark:text-ink-300">
            Download a JSON file with your profile, workspace memberships and the metadata of your
            datasets, experiments and runs. Raw files are not included.
          </p>
          <Button icon={Download} onClick={() => download.mutate()} disabled={download.isPending}>
            Download my data
          </Button>
        </div>
        {download.isError && <p role="alert" className="text-xs text-red-600">{errorMessage(download.error)}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#f1f1f3] pt-4 dark:border-ink-800">
          <p className="max-w-md text-sm text-ink-600 dark:text-ink-300">
            Permanently delete your account. Workspaces where you are the only member are deleted
            with it.
          </p>
          <Button icon={Trash2} onClick={() => setOpen(true)}
            className="!border-red-300 !text-red-700 hover:!bg-red-50 dark:!border-red-900 dark:!text-red-400 dark:hover:!bg-red-950/40">
            Delete my account
          </Button>
        </div>
      </div>
      <Dialog
        open={open}
        onClose={close}
        title="Delete your account?"
        description="This cannot be undone. You will be signed out everywhere."
        size="sm"
        footer={
          <>
            <Button onClick={close}>Cancel</Button>
            <Button variant="primary" disabled={!matches || del.isPending} onClick={() => del.mutate()}
              className="!border-red-600 !bg-red-600 hover:!bg-red-700">
              Delete account
            </Button>
          </>
        }
      >
        <Field label={`Type ${user?.email ?? 'your email'} to confirm`} htmlFor="acct-del-email">
          <input id="acct-del-email" className={inputClass} value={email} autoComplete="off"
            onChange={(e) => setEmail(e.target.value)} />
        </Field>
        {del.isError && <p role="alert" className="mt-3 text-sm text-red-600">{errorMessage(del.error)}</p>}
      </Dialog>
    </Card>
  );
}

export function AccountSettings() {
  return (
    <div className="space-y-5">
      <PageHeader title="Account" subtitle="Profile, password, theme, API keys and your data." />
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
        <div className="space-y-4">
          <ProfileCard />
          <PasswordCard />
        </div>
        <div className="space-y-4">
          <ThemeCard />
          <NotificationsCard />
      <Card header="API keys">
        <Link to="/account/api-keys"
          className="inline-flex items-center gap-1 text-sm font-medium text-accent-600 hover:underline dark:text-accent-400">
          Manage API keys
          <ChevronRight size={14} aria-hidden />
        </Link>
      </Card>
          <DataCard />
        </div>
      </div>
    </div>
  );
}
