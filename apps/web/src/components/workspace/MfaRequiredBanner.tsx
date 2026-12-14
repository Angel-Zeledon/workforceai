import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ShieldAlert, X } from 'lucide-react';
import { useMfaNotice } from '@/state/mfaNotice';

/**
 * Shown after the API refused a request because this workspace (or the
 * installation) requires two-step verification: links to the setup in
 * Account > Security, or asks to sign in again when a factor already exists.
 */
export function MfaRequiredBanner() {
  const { t } = useTranslation('account');
  const code = useMfaNotice((s) => s.code);
  const enrolled = useMfaNotice((s) => s.enrolled);
  const dismiss = useMfaNotice((s) => s.dismiss);
  if (!code) return null;
  return (
    <div
      role="alert"
      className="flex items-start gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
    >
      <ShieldAlert size={16} className="mt-0.5 shrink-0" aria-hidden />
      <span className="flex-1">
        {code === 'installation_requires_mfa' ? t('security.banner.installation') : t('security.banner.workspace')}{' '}
        {enrolled ? (
          t('security.banner.signInAgain')
        ) : (
          <Link to="/account?tab=security" className="font-medium underline" onClick={dismiss}>
            {t('security.banner.setUp')}
          </Link>
        )}
      </span>
      <button type="button" onClick={dismiss} aria-label={t('security.banner.dismiss')} className="shrink-0">
        <X size={16} aria-hidden />
      </button>
    </div>
  );
}
