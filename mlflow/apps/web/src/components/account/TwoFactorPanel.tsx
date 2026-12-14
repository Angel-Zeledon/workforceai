/**
 * Account > Security: two-step verification (authenticator app, security
 * keys, recovery codes).
 *
 * Changing factors asks for the account password again: the API answers
 * 403 `password_confirmation_required` when it wants it (never for
 * password-less single sign-on accounts), so every change first goes out
 * without a password and only then opens the password dialog.
 */
import { useId, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Copy, Download, Fingerprint, KeyRound, ShieldAlert, ShieldCheck, Smartphone } from 'lucide-react';
import { mfaApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { saveBlob } from '@/api/downloads';
import type { MfaFactor, MfaStatus, TotpSetup } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/Dialog';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { PasswordInput } from '@/components/PasswordInput';
import { QrCode } from '@/components/QrCode';
import { formatDate } from '@/i18n/format';
import { APP_NAME } from '@/config';
import { WebauthnCancelled, createCredential, webauthnSupported } from '@/lib/webauthn';
import { groupSecret } from './twoFactor.helpers';

const STATUS_KEY = ['auth', 'mfa'] as const;


/** The API wants the account password re-entered before this change. */
function isPasswordRequired(err: unknown): boolean {
  return parseApiError(err).code === 'password_confirmation_required';
}

function RecoveryCodesDialog({ codes, onClose }: { codes: string[]; onClose: () => void }) {
  const { t } = useTranslation('account');
  const [copied, setCopied] = useState(false);
  const text = codes.join('\n');
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('security.codes.title')}
      description={t('security.codes.body')}
      size="sm"
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            icon={Copy}
            onClick={() => {
              void navigator.clipboard?.writeText(text);
              setCopied(true);
            }}
          >
            {copied ? t('security.codes.copied') : t('security.codes.copy')}
          </Button>
          <Button
            icon={Download}
            onClick={() => saveBlob(new Blob([`${APP_NAME}\n\n${text}\n`], { type: 'text/plain' }), 'recovery-codes.txt')}
          >
            {t('security.codes.download')}
          </Button>
          <Button variant="primary" onClick={onClose}>
            {t('security.codes.done')}
          </Button>
        </div>
      }
    >
      <ul
        data-i18n-ignore
        aria-label={t('security.codes.listLabel')}
        className="grid grid-cols-2 gap-x-6 gap-y-1 rounded-md bg-ink-100 p-3 font-mono text-sm dark:bg-ink-800"
      >
        {codes.map((c) => (
          <li key={c}>{c}</li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-ink-500">{t('security.codes.once')}</p>
    </Dialog>
  );
}

function PasswordDialog({
  pending,
  error,
  onSubmit,
  onClose,
}: {
  pending: boolean;
  error: string | null;
  onSubmit: (password: string) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('account');
  const id = useId();
  const [password, setPassword] = useState('');
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password) onSubmit(password);
  };
  return (
    <Dialog open onClose={onClose} title={t('security.reauth.title')} description={t('security.reauth.body')} size="sm">
      <form onSubmit={submit} className="space-y-3">
        <label htmlFor={`${id}-pw`} className="mb-1 block text-xs font-medium text-ink-600 dark:text-ink-300">
          {t('security.reauth.password')}
        </label>
        <PasswordInput
          id={`${id}-pw`}
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button type="submit" variant="primary" disabled={!password || pending}>
            {t('security.reauth.confirm')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

function TotpSetupDialog({
  setup,
  onDone,
  onClose,
}: {
  setup: TotpSetup;
  onDone: (codes: string[]) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('account');
  const id = useId();
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [showSecret, setShowSecret] = useState(false);
  const confirm = useMutation({
    mutationFn: () => mfaApi.totpConfirm(code.replace(/\s+/g, ''), name.trim() || undefined),
    onSuccess: (r) => onDone(r.recovery_codes),
  });
  const ok = /^\d{6}$/.test(code.replace(/\s+/g, ''));
  return (
    <Dialog open onClose={onClose} title={t('security.totp.title')} size="md">
      <ol className="list-decimal space-y-4 pl-5 text-sm text-ink-700 dark:text-ink-200">
        <li>
          <p>{t('security.totp.scan')}</p>
          <div className="mt-3 flex flex-col items-start gap-3 sm:flex-row sm:items-center">
            <QrCode value={setup.otpauth_uri} label={t('security.totp.qrLabel')} size={176} />
            <div className="min-w-0">
              <button
                type="button"
                className="text-sm text-accent-700 underline hover:no-underline dark:text-accent-400"
                onClick={() => setShowSecret((v) => !v)}
                aria-expanded={showSecret}
              >
                {t('security.totp.cantScan')}
              </button>
              {showSecret && (
                <div className="mt-2">
                  <p className="text-xs text-ink-500">{t('security.totp.secretHint')}</p>
                  <div className="mt-1 flex items-center gap-2">
                    <code data-i18n-ignore className="rounded-md bg-ink-100 px-2 py-1.5 font-mono text-xs dark:bg-ink-800">
                      {groupSecret(setup.secret)}
                    </code>
                    <Button
                      icon={Copy}
                      aria-label={t('security.totp.copySecret')}
                      onClick={() => void navigator.clipboard?.writeText(setup.secret)}
                    />
                  </div>
                </div>
              )}
            </div>
          </div>
        </li>
        <li>
          <form
            id={`${id}-form`}
            onSubmit={(e) => {
              e.preventDefault();
              if (ok && !confirm.isPending) confirm.mutate();
            }}
            className="space-y-3"
          >
            <div>
              <label htmlFor={`${id}-code`} className="mb-1 block text-xs font-medium text-ink-600 dark:text-ink-300">
                {t('security.totp.code')}
              </label>
              <input
                id={`${id}-code`}
                className="input max-w-40 font-mono tracking-widest"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={7}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </div>
            <div>
              <label htmlFor={`${id}-name`} className="mb-1 block text-xs font-medium text-ink-600 dark:text-ink-300">
                {t('security.totp.name')}
              </label>
              <input
                id={`${id}-name`}
                className="input max-w-xs"
                maxLength={64}
                placeholder={t('security.totp.namePlaceholder')}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            {confirm.error && (
              <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(confirm.error)}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
              <Button type="submit" variant="primary" disabled={!ok || confirm.isPending}>
                {confirm.isPending ? t('security.totp.confirming') : t('security.totp.confirm')}
              </Button>
            </div>
          </form>
        </li>
      </ol>
    </Dialog>
  );
}

function KeyNameDialog({
  passkey,
  pending,
  error,
  onSubmit,
  onClose,
}: {
  /** A passkey (signs in on its own) rather than a security key used as second step. */
  passkey: boolean;
  pending: boolean;
  error: string | null;
  onSubmit: (name: string) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('account');
  const id = useId();
  const [name, setName] = useState('');
  const k = passkey ? 'security.passkey' : 'security.key';
  const defaultName = t(`${k}.defaultName`);
  return (
    <Dialog open onClose={onClose} title={t(`${k}.title`)} description={t(`${k}.body`)} size="sm">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit(name.trim() || defaultName);
        }}
        className="space-y-3"
      >
        <label htmlFor={`${id}-name`} className="mb-1 block text-xs font-medium text-ink-600 dark:text-ink-300">
          {t('security.key.name')}
        </label>
        <input
          id={`${id}-name`}
          className="input"
          maxLength={64}
          placeholder={defaultName}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        {error && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t('actions.cancel', { ns: 'common' })}</Button>
          <Button type="submit" variant="primary" disabled={pending}>
            {pending ? t('security.key.waiting') : t('security.key.register')}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

type Pending =
  | { kind: 'totp' }
  | { kind: 'key'; name: string; passkey: boolean }
  | { kind: 'remove'; factor: MfaFactor }
  | { kind: 'regenerate' };

export function TwoFactorPanel() {
  const { t } = useTranslation('account');
  const qc = useQueryClient();
  const status = useQuery({ queryKey: STATUS_KEY, queryFn: mfaApi.status });
  const [setup, setSetup] = useState<TotpSetup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const [askPassword, setAskPassword] = useState<Pending | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<MfaFactor | null>(null);
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const [keyDialog, setKeyDialog] = useState<'key' | 'passkey' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = () => qc.invalidateQueries({ queryKey: STATUS_KEY });

  /** Every change that may ask for the password. `password` undefined = first try. */
  const run = useMutation({
    mutationFn: async ({ action, password }: { action: Pending; password?: string }) => {
      switch (action.kind) {
        case 'totp':
          return { kind: 'totp' as const, setup: await mfaApi.totpSetup(password) };
        case 'regenerate':
          return { kind: 'codes' as const, codes: (await mfaApi.regenerateRecoveryCodes(password)).recovery_codes };
        case 'remove':
          return { kind: 'status' as const, status: await mfaApi.removeFactor(action.factor.id, password) };
        case 'key': {
          const { options, state } = await mfaApi.webauthnRegisterOptions(password, action.passkey);
          const credential = await createCredential(options);
          const r = await mfaApi.webauthnRegisterVerify({ state, name: action.name, credential });
          return { kind: 'codes' as const, codes: r.recovery_codes };
        }
      }
    },
    onMutate: () => {
      setError(null);
      setDialogError(null);
      setNotice(null);
    },
    onSuccess: (r, { action }) => {
      setAskPassword(null);
      setConfirmRemove(null);
      setConfirmRegenerate(false);
      setKeyDialog(null);
      if (r.kind === 'totp') setSetup(r.setup);
      else if (r.kind === 'status') {
        qc.setQueryData(STATUS_KEY, r.status);
        setNotice(t('security.removed', { name: action.kind === 'remove' ? action.factor.name : '' }));
      } else {
        if (r.codes.length) setCodes(r.codes);
        if (action.kind === 'key') setNotice(t(action.passkey ? 'security.passkey.added' : 'security.key.added'));
        void refresh();
      }
    },
    onError: (err, { action, password }) => {
      if (isPasswordRequired(err) && password === undefined) {
        setConfirmRemove(null);
        setConfirmRegenerate(false);
        setKeyDialog(null);
        setAskPassword(action);
        return;
      }
      const message = err instanceof WebauthnCancelled ? t('security.key.cancelled') : errorMessage(err);
      if (askPassword || confirmRemove || confirmRegenerate || keyDialog) setDialogError(message);
      else setError(message);
    },
  });

  const s: MfaStatus | undefined = status.data;
  const hasTotp = !!s?.factors.some((f) => f.kind === 'totp');
  const keysSupported = webauthnSupported();

  return (
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
      <Card
        header={
          <>
            {s?.enabled ? (
              <ShieldCheck className="h-4 w-4 text-success-600" aria-hidden />
            ) : (
              <ShieldAlert className="h-4 w-4 text-ink-500" aria-hidden />
            )}
            <span>{t('security.title')}</span>
          </>
        }
      >
        <p className="mb-3 text-sm text-ink-600 dark:text-ink-300">{t('security.intro')}</p>
        {status.isLoading && <p className="text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</p>}
        {status.isError && (
          <div className="space-y-2">
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(status.error)}
            </p>
            <Button onClick={() => void status.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
          </div>
        )}
        {s && (
          <div className="space-y-4">
            {s.required_by.length > 0 && (
              <div
                role={s.enabled ? 'note' : 'alert'}
                className={
                  s.enabled
                    ? 'rounded-lg border border-accent-200 bg-accent-50 px-3 py-2.5 text-sm text-accent-900 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-100'
                    : 'rounded-lg border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100'
                }
              >
                {t(s.enabled ? 'security.requiredByOn' : 'security.requiredByOff', {
                  workspaces: s.required_by.join(', '),
                })}
              </div>
            )}
            <p className="text-sm font-medium text-ink-900 dark:text-ink-50">
              {s.enabled ? t('security.statusOn') : t('security.statusOff')}
            </p>

            {s.factors.length === 0 ? (
              <p className="text-sm text-ink-500">{t('security.noFactors')}</p>
            ) : (
              <ul className="divide-y divide-ink-100 dark:divide-ink-800" aria-label={t('security.factorsLabel')}>
                {s.factors.map((f) => (
                  <li key={f.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                    <div className="flex min-w-0 items-start gap-2">
                      {f.kind === 'totp' ? (
                        <Smartphone className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
                      ) : f.passkey ? (
                        <Fingerprint className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
                      ) : (
                        <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
                      )}
                      <div className="min-w-0">
                        <p className="flex items-center gap-2 text-sm font-medium text-ink-900 dark:text-ink-50">
                          <span className="truncate">{f.name}</span>
                          {f.passkey && (
                            <span className="shrink-0 rounded-full border border-accent-200 bg-accent-50 px-2 py-0.5 text-[11px] font-medium text-accent-800 dark:border-accent-800 dark:bg-accent-950 dark:text-accent-200">
                              {t('security.passkey.badge')}
                            </span>
                          )}
                        </p>
                        <p className="text-xs text-ink-500">
                          {t(f.kind === 'totp' ? 'security.kindTotp' : f.passkey ? 'security.kindPasskey' : 'security.kindKey')}
                          {' · '}
                          {t('security.added', { date: formatDate(f.created_at, 'date') })}
                          {' · '}
                          {f.last_used_at
                            ? t('security.lastUsed', { date: formatDate(f.last_used_at, 'date') })
                            : t('security.neverUsed')}
                        </p>
                      </div>
                    </div>
                    <Button
                      className="!text-red-600 dark:!text-red-400"
                      disabled={run.isPending}
                      onClick={() => {
                        setDialogError(null);
                        setConfirmRemove(f);
                      }}
                      aria-label={t('security.removeAria', { name: f.name })}
                    >
                      {t('security.remove')}
                    </Button>
                  </li>
                ))}
              </ul>
            )}

            <div className="flex flex-wrap gap-2">
              {!hasTotp && (
                <Button
                  variant="primary"
                  icon={Smartphone}
                  disabled={run.isPending}
                  onClick={() => run.mutate({ action: { kind: 'totp' } })}
                >
                  {t('security.setupTotp')}
                </Button>
              )}
              {s.webauthn_available && keysSupported && (
                <Button
                  icon={KeyRound}
                  disabled={run.isPending}
                  onClick={() => {
                    setDialogError(null);
                    setKeyDialog('key');
                  }}
                >
                  {t('security.addKey')}
                </Button>
              )}
              {s.webauthn_available && keysSupported && (
                <Button
                  icon={Fingerprint}
                  disabled={run.isPending}
                  onClick={() => {
                    setDialogError(null);
                    setKeyDialog('passkey');
                  }}
                >
                  {t('security.passkey.add')}
                </Button>
              )}
            </div>
            {s.webauthn_available && keysSupported && (
              <p className="text-xs text-ink-500">{t('security.passkey.explain')}</p>
            )}
            {!hasTotp && s.factors.length === 0 && <p className="text-xs text-ink-500">{t('security.appsHint')}</p>}
            {error && (
              <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                {error}
              </p>
            )}
            {notice && (
              <p role="status" className="text-sm text-ink-600 dark:text-ink-300">
                {notice}
              </p>
            )}
          </div>
        )}
      </Card>

      {s?.enabled && (
        <Card header={t('security.codes.header')}>
          <p className="text-sm text-ink-600 dark:text-ink-300">{t('security.codes.intro')}</p>
          <p className="mt-2 text-sm font-medium text-ink-900 dark:text-ink-50">
            {t('security.codes.left', { count: s.recovery_codes_left })}
          </p>
          <Button
            className="mt-3"
            disabled={run.isPending}
            onClick={() => {
              setDialogError(null);
              setConfirmRegenerate(true);
            }}
          >
            {t('security.codes.regenerate')}
          </Button>
        </Card>
      )}

      {setup && (
        <TotpSetupDialog
          setup={setup}
          onClose={() => setSetup(null)}
          onDone={(next) => {
            setSetup(null);
            setNotice(t('security.totp.added'));
            if (next.length) setCodes(next);
            void refresh();
          }}
        />
      )}
      {codes && <RecoveryCodesDialog codes={codes} onClose={() => setCodes(null)} />}
      {askPassword && (
        <PasswordDialog
          pending={run.isPending}
          error={dialogError}
          onClose={() => setAskPassword(null)}
          onSubmit={(password) => run.mutate({ action: askPassword, password })}
        />
      )}
      {keyDialog && (
        <KeyNameDialog
          passkey={keyDialog === 'passkey'}
          pending={run.isPending}
          error={dialogError}
          onClose={() => setKeyDialog(null)}
          onSubmit={(name) => run.mutate({ action: { kind: 'key', name, passkey: keyDialog === 'passkey' } })}
        />
      )}
      <ConfirmDialog
        open={!!confirmRemove}
        title={t('security.removeTitle', { name: confirmRemove?.name ?? '' })}
        body={
          s && s.factors.length === 1 && s.required_by.length > 0
            ? t('security.removeLastRequired', { workspaces: s.required_by.join(', ') })
            : s && s.factors.length === 1
              ? t('security.removeLast')
              : t('security.removeBody')
        }
        confirmLabel={t('security.remove')}
        pending={run.isPending}
        error={dialogError ?? undefined}
        onConfirm={() => confirmRemove && run.mutate({ action: { kind: 'remove', factor: confirmRemove } })}
        onClose={() => setConfirmRemove(null)}
      />
      <ConfirmDialog
        open={confirmRegenerate}
        title={t('security.codes.regenerateTitle')}
        body={t('security.codes.regenerateBody')}
        confirmLabel={t('security.codes.regenerate')}
        danger={false}
        pending={run.isPending}
        error={dialogError ?? undefined}
        onConfirm={() => run.mutate({ action: { kind: 'regenerate' } })}
        onClose={() => setConfirmRegenerate(false)}
      />
    </div>
  );
}
