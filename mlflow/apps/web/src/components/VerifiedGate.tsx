import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { authApi } from '@/api/endpoints';
import { FullPageLoader } from '@/components/FullPageState';
import { VerifyEmailPending } from '@/pages/VerifyEmail';

/**
 * Sits inside `<AuthGate>` around the app shell. A user whose email still
 * needs verifying sees only the "check your inbox" screen: the shell and
 * its queries never mount, so nothing hits the API's 403 gate. Shares the
 * `['auth', 'me']` query with `<Layout>`; a failed lookup falls through to
 * the shell, which already handles a missing user.
 */
export function VerifiedGate({ children }: { children: React.ReactNode }) {
  const { t } = useTranslation('auth');
  const me = useQuery({ queryKey: ['auth', 'me'], queryFn: authApi.me, staleTime: 60_000 });
  if (me.isPending) return <FullPageLoader label={t('gate.restoring')} />;
  if (me.data?.email_verification_pending) return <VerifyEmailPending email={me.data.email} />;
  return <>{children}</>;
}
