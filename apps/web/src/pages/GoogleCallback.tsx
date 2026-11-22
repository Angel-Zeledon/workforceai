import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CircleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { useAuthStore } from '@/state/auth';
import { FullPageLoader, FullPageMessage } from '@/components/FullPageState';

/**
 * Landing page of "Continue with Google". The API ends the OAuth flow with a
 * redirect to `/auth/google/callback#rt=<refresh token>`; the fragment never
 * reaches a server or a log. We scrub it from the address bar, redeem it
 * once through `/auth/refresh` (a refresh token rotates, so it must not be
 * sent twice: the ref guard keeps StrictMode from doing that) and sign in.
 */
export function GoogleCallback() {
  const { t } = useTranslation('auth');
  const nav = useNavigate();
  const setTokens = useAuthStore((s) => s.setTokens);
  const started = useRef(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const rt = new URLSearchParams(window.location.hash.replace(/^#/, '')).get('rt');
    window.history.replaceState(null, '', window.location.pathname);
    if (!rt) {
      setFailed(true);
      return;
    }
    authApi
      .refresh(rt)
      .then((pair) => {
        setTokens(pair);
        nav('/', { replace: true });
      })
      .catch(() => setFailed(true));
  }, [nav, setTokens]);

  if (failed) {
    return (
      <FullPageMessage
        icon={<CircleAlert size={22} aria-hidden />}
        title={t('google.errors.title')}
        body={t('google.errors.state_invalid')}
        role="alert"
      >
        <Link to="/login" className="btn-accent w-full">
          {t('google.backToSignIn')}
        </Link>
      </FullPageMessage>
    );
  }
  return <FullPageLoader label={t('google.signingIn')} />;
}
