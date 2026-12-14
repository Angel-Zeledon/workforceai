/**
 * "Sign in with a passkey": a password-less sign-in. The browser offers the
 * passkeys it holds for this site; the one picked verifies the person (PIN or
 * biometrics), so it stands for both the password and the second step.
 */
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Fingerprint } from 'lucide-react';
import { mfaApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { TokenPair } from '@/api/types';
import { WebauthnCancelled, getAssertion, webauthnSupported } from '@/lib/webauthn';

export function PasskeyButton({ onSuccess, onStart }: { onSuccess: (pair: TokenPair) => void; onStart?: () => void }) {
  const { t } = useTranslation('auth');
  const signIn = useMutation({
    mutationFn: async () => {
      const { options, state } = await mfaApi.passkeyOptions();
      const credential = await getAssertion(options);
      return mfaApi.passkeyLogin({ state, credential });
    },
    onMutate: onStart,
    onSuccess,
  });
  if (!webauthnSupported()) return null;
  const err = signIn.error;
  return (
    <div className="space-y-2">
      <button
        type="button"
        className="btn-secondary w-full"
        disabled={signIn.isPending}
        onClick={() => signIn.mutate()}
      >
        <Fingerprint size={16} aria-hidden />
        {signIn.isPending ? t('passkey.waiting') : t('passkey.signIn')}
      </button>
      {err && (
        <p role="alert" className="error">
          {err instanceof WebauthnCancelled ? t('passkey.cancelled') : errorMessage(err)}
        </p>
      )}
    </div>
  );
}
