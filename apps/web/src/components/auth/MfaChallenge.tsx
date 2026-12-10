/**
 * The second sign-in step: after the password (or Google) step answered
 * `mfa_required`, ask for an authenticator code, a recovery code or a
 * security key, then hand the token pair back exactly like a normal sign-in.
 *
 * Used by `Login` and `GoogleCallback`.
 */
import { useId, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import { KeyRound } from 'lucide-react';
import { mfaApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import type { MfaChallengeData, MfaRestartCode } from './mfaChallenge.helpers';
import type { LoginMfaRequest, TokenPair } from '@/api/types';
import { WebauthnCancelled, getAssertion, webauthnSupported } from '@/lib/webauthn';

export interface MfaChallengeProps extends MfaChallengeData {
  /** Sign-in completed. */
  onSuccess: (pair: TokenPair) => void;
  /** The pending sign-in expired or is invalid: go back to the first step. */
  onRestart: (code: MfaRestartCode) => void;
}

type Mode = 'totp' | 'recovery';

export function MfaChallenge({ mfaToken, methods, onSuccess, onRestart }: MfaChallengeProps) {
  const { t } = useTranslation('auth');
  const id = useId();
  const hasTotp = methods.includes('totp');
  const hasRecovery = methods.includes('recovery') || hasTotp;
  const keyAvailable = methods.includes('webauthn') && webauthnSupported();
  const [mode, setMode] = useState<Mode>(hasTotp ? 'totp' : 'recovery');
  const [code, setCode] = useState('');
  const [pending, setPending] = useState<'code' | 'key' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fail = (err: unknown) => {
    const p = parseApiError(err);
    if (p.code === 'mfa_token_invalid' || p.code === 'mfa_token_expired') {
      onRestart(p.code);
      return;
    }
    if (err instanceof WebauthnCancelled) setError(t('mfa.keyCancelled'));
    else setError(errorMessage(err));
    if (p.code === 'mfa_code_invalid') setCode('');
  };

  const send = async (body: Omit<LoginMfaRequest, 'mfa_token'>, kind: 'code' | 'key') => {
    setPending(kind);
    setError(null);
    try {
      const pair = await mfaApi.loginMfa({ mfa_token: mfaToken, ...body });
      onSuccess(pair);
    } catch (err) {
      fail(err);
    } finally {
      setPending(null);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const value = mode === 'totp' ? code.replace(/\s+/g, '') : code.trim();
    if (!value || pending) return;
    void send(mode === 'totp' ? { code: value } : { recovery_code: value }, 'code');
  };

  const signInWithKey = async () => {
    setPending('key');
    setError(null);
    try {
      const { options, state } = await mfaApi.loginWebauthnOptions(mfaToken);
      const credential = await getAssertion(options);
      await send({ webauthn: { state, credential } }, 'key');
    } catch (err) {
      fail(err);
      setPending(null);
    }
  };

  const codeOk = mode === 'totp' ? /^\d{6}$/.test(code.replace(/\s+/g, '')) : code.trim().length >= 6;

  return (
    <div className="space-y-5">
      <header>
        <h1 className="h-page">{t('mfa.title')}</h1>
        <p className="mt-2 text-sm muted">{mode === 'totp' ? t('mfa.introCode') : t('mfa.introRecovery')}</p>
      </header>
      <form onSubmit={submit} className="card space-y-5">
        {mode === 'totp' ? (
          <div>
            <label className="field" htmlFor={`${id}-code`}>
              {t('mfa.codeLabel')}
            </label>
            <input
              id={`${id}-code`}
              className="input font-mono tracking-widest"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9 ]*"
              maxLength={7}
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
            <p className="hint mt-1">{t('mfa.codeHint')}</p>
          </div>
        ) : (
          <div>
            <label className="field" htmlFor={`${id}-recovery`}>
              {t('mfa.recoveryLabel')}
            </label>
            <input
              id={`${id}-recovery`}
              className="input font-mono"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              maxLength={32}
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
            <p className="hint mt-1">{t('mfa.recoveryHint')}</p>
          </div>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <button type="submit" className="btn-accent w-full" disabled={!codeOk || pending !== null}>
          {pending === 'code' ? t('mfa.verifying') : t('mfa.verify')}
        </button>
        {keyAvailable && (
          <button
            type="button"
            className="btn-secondary flex w-full items-center justify-center gap-2"
            disabled={pending !== null}
            onClick={() => void signInWithKey()}
          >
            <KeyRound size={16} aria-hidden />
            {pending === 'key' ? t('mfa.keyWaiting') : t('mfa.useKey')}
          </button>
        )}
        <div className="flex flex-col items-center gap-2 text-sm">
          {hasTotp && hasRecovery && (
            <button
              type="button"
              className="text-accent-700 underline hover:no-underline dark:text-accent-400"
              onClick={() => {
                setMode(mode === 'totp' ? 'recovery' : 'totp');
                setCode('');
                setError(null);
              }}
            >
              {mode === 'totp' ? t('mfa.useRecovery') : t('mfa.useCode')}
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
