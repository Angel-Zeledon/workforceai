import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CircleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import type { TokenPair } from '@/api/types';
import { useAuthStore } from '@/state/auth';
import { FullPageLoader, FullPageMessage } from '@/components/FullPageState';
import { MfaChallenge } from '@/components/auth/MfaChallenge';
import {
  mfaChallengeFromHash,
  type MfaChallengeData,
  type MfaRestartCode,
} from '@/components/auth/mfaChallenge.helpers';
import { AuthShell } from '@/pages/Login';

/**
 * Landing page of "Continue with Google" (and of SAML / OIDC single sign-on).
 * The API ends the flow with a redirect to `/auth/google/callback#rt=<refresh
 * token>`; the fragment never reaches a server or a log. We scrub it from the
 * address bar, redeem it once through `/auth/refresh` (a refresh token
 * rotates, so it must not be sent twice: the ref guard keeps StrictMode from
 * doing that) and sign in.
 *
 * An account with two-factor authentication gets
 * `#mfa_token=<t>&methods=totp,recovery` instead: the same second step as the
 * password sign-in is shown here, then the session starts the same way.
 */
export function GoogleCallback() {
  const { t } = useTranslation('auth');
  const nav = useNavigate();
  const setTokens = useAuthStore((s) => s.setTokens);
  const started = useRef(false);
  const [failed, setFailed] = useState<MfaRestartCode | 'state_invalid' | null>(null);
  const [challenge, setChallenge] = useState<MfaChallengeData | null>(null);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const hash = window.location.hash;
    window.history.replaceState(null, '', window.location.pathname);
    const mfa = mfaChallengeFromHash(hash);
    if (mfa) {
      setChallenge(mfa);
      return;
    }
    const rt = new URLSearchParams(hash.replace(/^#/, '')).get('rt');
    if (!rt) {
      setFailed('state_invalid');
      return;
    }
    authApi
      .refresh(rt)
      .then((pair) => {
        setTokens(pair);
        nav('/', { replace: true });
      })
      .catch(() => setFailed('state_invalid'));
  }, [nav, setTokens]);

  if (failed) {
    return (
      <FullPageMessage
        icon={<CircleAlert size={22} aria-hidden />}
        title={t('google.errors.title')}
        body={failed === 'state_invalid' ? t('google.errors.state_invalid') : t(`mfa.restart.${failed}`)}
        role="alert"
      >
        <Link to="/login" className="btn-accent w-full">
          {t('google.backToSignIn')}
        </Link>
      </FullPageMessage>
    );
  }
  if (challenge) {
    return (
      <AuthShell>
        <MfaChallenge
          mfaToken={challenge.mfaToken}
          methods={challenge.methods}
          onSuccess={(pair: TokenPair) => {
            setTokens(pair);
            nav('/', { replace: true });
          }}
          onRestart={(code) => {
            setChallenge(null);
            setFailed(code);
          }}
        />
        <p className="mt-5 text-center text-sm">
          <Link to="/login" className="text-accent-700 underline hover:no-underline dark:text-accent-400">
            {t('mfa.backToSignIn')}
          </Link>
        </p>
      </AuthShell>
    );
  }
  return <FullPageLoader label={t('google.signingIn')} />;
}
