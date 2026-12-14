/**
 * /account — profile, password, two-step verification, theme, language, API keys and the user's data rights
 * (export + account deletion).
 */

import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Switch } from '@/components/ui/Switch';
import type { NotificationPrefs } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { useAuthStore } from '@/state/auth';
import { LanguagePicker, ThemePicker } from '@/components/PreferencePickers';
import { PageHeader } from '@/components/ui/PageHeader';
import { Tabs } from '@/components/ui/Tabs';
import { PasswordInput } from '@/components/PasswordInput';
import { MIN_PASSWORD, MAX_PASSWORD_BYTES, passwordBytes } from '@/components/passwordRules';
import { useUrlTab } from '@/nav/useUrlTab';
import { ApiKeysPanel } from '@/pages/ApiKeysScreen';
import { ConnectEditorPanel } from '@/components/account/ConnectEditorPanel';
import { TwoFactorPanel } from '@/components/account/TwoFactorPanel';
import { PersonaPicker } from '@/components/personas/PersonaPicker';

const inputClass =
  'w-full rounded-[9px] border border-ink-200 bg-white px-3 py-2 text-sm text-ink-900 ' +
  'dark:border-ink-700 dark:bg-ink-950 dark:text-ink-50 focus:outline-none focus:ring-2 focus:ring-accent-500';

function Field({ label, htmlFor, help, children }: { label: string; htmlFor: string; help?: HelpId; children: ReactNode }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-1">
        <label htmlFor={htmlFor} className="block text-xs font-medium text-ink-600 dark:text-ink-300">
          {label}
        </label>
        {help ? <HelpTip id={help} /> : null}
      </div>
      {children}
    </div>
  );
}

function ProfileCard() {
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);
  const { t } = useTranslation('account');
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
    <Card header={t('profile.header')}>
      <form onSubmit={onSubmit} className="max-w-md space-y-3">
        <Field label={t('fields.email', { ns: 'common' })} htmlFor="acct-email" help="account.acctEmail">
          <input id="acct-email" className={`${inputClass} opacity-70`} value={user?.email ?? ''} readOnly />
        </Field>
        <Field label={t('profile.displayName')} htmlFor="acct-name" help="account.acctDisplayName">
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
            {t('profile.save')}
          </Button>
          {save.isSuccess && <span role="status" className="text-xs text-ink-500">{t('states.saved', { ns: 'common' })}</span>}
          {save.isError && <span role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(save.error)}</span>}
        </div>
      </form>
    </Card>
  );
}

function PasswordCard() {
  const { t } = useTranslation('account');
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [show, setShow] = useState(false);
  const mismatch = confirm.length > 0 && next !== confirm;
  const tooLong = passwordBytes(next) > MAX_PASSWORD_BYTES;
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
    if (!mismatch && !tooLong) change.mutate();
  };
  return (
    <Card header={<WithHelp id="account.acctSessions">{t('password.header')}</WithHelp>}>
      <form onSubmit={onSubmit} className="max-w-md space-y-3">
        <Field label={t('password.current')} htmlFor="acct-cur" help="account.acctCurrentPassword">
          <PasswordInput id="acct-cur" autoComplete="current-password" required className={inputClass}
            shown={show} onShownChange={setShow} value={current} onChange={(e) => setCurrent(e.target.value)} />
        </Field>
        <Field label={t('password.new')} htmlFor="acct-new" help="account.passwordRules">
          <PasswordInput id="acct-new" autoComplete="new-password" required minLength={MIN_PASSWORD}
            className={inputClass} shown={show} onShownChange={setShow} aria-invalid={tooLong || undefined}
            aria-describedby={tooLong ? 'acct-new-error' : undefined}
            value={next} onChange={(e) => setNext(e.target.value)} />
        </Field>
        {tooLong && <p id="acct-new-error" role="alert" className="text-xs text-danger-700 dark:text-danger-400">{t('password.tooLong', { max: MAX_PASSWORD_BYTES })}</p>}
        <Field label={t('password.confirm')} htmlFor="acct-confirm" help="account.acctConfirmPassword">
          <PasswordInput id="acct-confirm" autoComplete="new-password" required className={inputClass}
            shown={show} onShownChange={setShow} value={confirm} onChange={(e) => setConfirm(e.target.value)} />
        </Field>
        {mismatch && <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{t('password.mismatch')}</p>}
        <p className="text-xs text-ink-500">{t('password.signsOutOthers')}</p>
        <div className="flex items-center gap-3">
          <Button type="submit" variant="primary" disabled={change.isPending || mismatch || tooLong}>
            {t('password.submit')}
          </Button>
          {change.isSuccess && <span role="status" className="text-xs text-ink-500">{t('password.changed')}</span>}
          {change.isError && <span role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(change.error)}</span>}
        </div>
      </form>
    </Card>
  );
}

function ThemeCard() {
  const { t } = useTranslation();
  return (
    <Card header={<WithHelp id="account.acctTheme">{t('theme.label')}</WithHelp>}>
      <div className="max-w-md">
        <ThemePicker showLabels />
      </div>
    </Card>
  );
}

function LanguageCard() {
  const { t } = useTranslation('account');
  return (
    <Card header={<WithHelp id="account.acctLanguage">{t('language.header')}</WithHelp>}>
      <div className="max-w-xs">
        <LanguagePicker />
      </div>
      <p className="mt-2 text-xs text-ink-500">{t('language.hint')}</p>
    </Card>
  );
}

const NOTIFICATION_ROWS = [
  { key: 'run_failed', label: 'notifications.runFailed', hint: 'notifications.runFailedHint', help: 'account.acctNotifRunFailed' },
  { key: 'run_finished', label: 'notifications.runFinished', hint: 'notifications.runFinishedHint', help: 'account.acctNotifRunFinished' },
  { key: 'drift_alert', label: 'notifications.driftAlert', hint: 'notifications.driftAlertHint', help: 'deploy.driftScore' },
  { key: 'cost_alert', label: 'notifications.costAlert', hint: 'notifications.costAlertHint', help: 'workspace.costBudgets' },
] as const satisfies readonly { key: keyof NotificationPrefs; label: string; hint: string; help: HelpId }[];

function NotificationsCard() {
  const qc = useQueryClient();
  const { t } = useTranslation('account');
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
      cost_alert: current.cost_alert,
      [key]: value,
    });
  };
  return (
    <Card header={t('notifications.header')}>
      {prefs.isError && (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">{errorMessage(prefs.error)}</p>
      )}
      {prefs.isLoading && <p className="text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</p>}
      {current && (
        <div className="space-y-3">
          {!current.email_enabled && (
            <p className="text-sm text-ink-500">{t('notifications.emailDisabled')}</p>
          )}
          <ul className="divide-y divide-ink-100 dark:divide-ink-800">
            {NOTIFICATION_ROWS.map((row) => (
              <li key={row.key} className="flex items-center justify-between gap-4 py-3">
                <div>
                  <p className="inline-flex items-center gap-1 text-sm font-medium text-ink-900 dark:text-ink-50">
                    {t(row.label)}
                    <HelpTip id={row.help} />
                  </p>
                  <p className="text-xs text-ink-500">{t(row.hint)}</p>
                </div>
                <Switch
                  aria-label={t(row.label)}
                  checked={current[row.key] ?? true}
                  disabled={save.isPending || !current.email_enabled}
                  onChange={(v) => toggle(row.key, v)}
                />
              </li>
            ))}
          </ul>
          {save.isError && (
            <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(save.error)}</p>
          )}
        </div>
      )}
    </Card>
  );
}

function DataCard() {
  const user = useAuthStore((s) => s.user);
  const navigate = useNavigate();
  const { t } = useTranslation('account');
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
    <Card header={<WithHelp id="account.acctYourData">{t('data.header')}</WithHelp>}>
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="max-w-md text-sm text-ink-600 dark:text-ink-300">{t('data.exportBody')} <HelpTip id="account.acctExport" /></p>
          <Button icon={Download} onClick={() => download.mutate()} disabled={download.isPending}>
            {t('data.export')}
          </Button>
        </div>
        {download.isError && <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">{errorMessage(download.error)}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#f1f1f3] pt-4 dark:border-ink-800">
          <p className="max-w-md text-sm text-ink-600 dark:text-ink-300">{t('data.deleteBody')}</p>
          <Button icon={Trash2} onClick={() => setOpen(true)}
            className="!border-red-300 !text-red-700 hover:!bg-red-50 dark:!border-red-900 dark:!text-red-400 dark:hover:!bg-red-950/40">
            {t('data.delete')}
          </Button>
        </div>
      </div>
      <Dialog
        open={open}
        onClose={close}
        title={t('data.dialogTitle')}
        description={t('data.dialogBody')}
        size="sm"
        footer={
          <>
            <Button onClick={close}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button variant="primary" disabled={!matches || del.isPending} onClick={() => del.mutate()}
              className="!border-red-600 !bg-red-600 hover:!bg-red-700">
              {t('data.confirmDelete')}
            </Button>
          </>
        }
      >
        <Field label={t('data.typeToConfirm', { email: user?.email ?? t('data.yourEmail') })} htmlFor="acct-del-email" help="account.acctDeleteConfirm">
          <input id="acct-del-email" className={inputClass} value={email} autoComplete="off"
            onChange={(e) => setEmail(e.target.value)} />
        </Field>
        {del.isError && <p role="alert" className="mt-3 text-sm text-danger-700 dark:text-danger-400">{errorMessage(del.error)}</p>}
      </Dialog>
    </Card>
  );
}

function ProfilePanel() {
  return (
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
      <div className="space-y-4">
        <ProfileCard />
        <PasswordCard />
      </div>
      <div className="space-y-4">
        <ThemeCard />
        <LanguageCard />
        <NotificationsCard />
        <DataCard />
      </div>
    </div>
  );
}

/** Tab ids (`?tab=`): `profile` (default), `security` (two-step verification), `api-keys` and `editor`. */
export function AccountSettings() {
  const { t } = useTranslation('account');
  const tab = useUrlTab({
    tabs: [
      { value: 'profile', label: t('tabs.profile') },
      { value: 'security', label: t('tabs.security') },
      { value: 'api-keys', label: t('tabs.apiKeys') },
      { value: 'editor', label: t('tabs.connect') },
    ],
    'aria-label': t('tabs.label'),
  });
  const { hash } = useLocation();
  useEffect(() => {
    if (hash !== '#persona') return;
    const frame = requestAnimationFrame(() => document.getElementById('persona')?.scrollIntoView?.({ block: 'start' }));
    return () => cancelAnimationFrame(frame);
  }, [hash]);
  return (
    <div className="space-y-5">
      <PageHeader title={t('title')} meta={t('subtitle')} tabs={<Tabs {...tab.tabsProps} />} />
      <div {...tab.panelProps}>{tab.value === 'security' ? (
          <TwoFactorPanel />
        ) : tab.value === 'api-keys' ? (
          <ApiKeysPanel />
        ) : tab.value === 'editor' ? (
          <ConnectEditorPanel />
        ) : (
          <div className="space-y-5">
            <ProfilePanel />
            {/* nav-personas: the persona preset (menu order, home page, phone tabs). */}
            <div id="persona" className="card scroll-mt-20">
              <PersonaPicker variant="form" />
            </div>
          </div>
        )}</div>
    </div>
  );
}
